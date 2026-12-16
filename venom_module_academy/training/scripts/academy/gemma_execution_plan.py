"""Estimate and select the execution target without contacting a provider."""

from __future__ import annotations

from dataclasses import dataclass
from math import ceil
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from .gemma_conversation_compare import fingerprint, read

Positive = Annotated[int, Field(gt=0)]
Nonnegative = Annotated[int, Field(ge=0)]
Target = Literal["local", "vast"]


class RuntimeEstimate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    evidence: str = Field(min_length=1)
    qualified: bool
    startup_seconds: Positive
    verify_seconds: Nonnegative
    seconds_per_turn: Positive
    seconds_per_update: Positive
    collect_seconds: Positive
    close_seconds: Positive
    hourly_microusd: Nonnegative


class VastEstimate(RuntimeEstimate):
    download_mbps: Positive
    upload_mbps: Positive
    transfer_microusd: Nonnegative
    intervention_seconds: Annotated[int, Field(ge=0, le=300)] = 60


class Estimates(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    max_wall_seconds: Positive
    max_vast_seconds: Positive
    max_vast_microusd: Positive
    max_total_microusd: Positive
    review_seconds: Positive
    review_microusd: Nonnegative
    local: RuntimeEstimate | None = None
    vast: VastEstimate | None = None


@dataclass(frozen=True)
class Workload:
    weights_bytes: int
    bundle_bytes: int
    dev_turns: int
    control_updates: int
    candidate_updates: int
    probe_turns: int | None = None


def _option(
    target: Target,
    runtime: RuntimeEstimate,
    workload: Workload,
    limits: Estimates,
    *,
    max_hourly_microusd: int | None,
):
    broad = workload.probe_turns is not None
    probe_turns = workload.probe_turns if broad else workload.dev_turns
    productive = {
        "baseline_nf4": probe_turns * runtime.seconds_per_turn,
        "train_control": workload.control_updates * runtime.seconds_per_update,
        "train_candidate": workload.candidate_updates * runtime.seconds_per_update,
        "generate_dev": (3 if broad else 2)
        * workload.dev_turns
        * runtime.seconds_per_turn,
    }
    before = {"startup": runtime.startup_seconds}
    transfer_cost = 0
    if isinstance(runtime, VastEstimate):
        before["upload_bundles"] = ceil(
            workload.bundle_bytes * 8 / (runtime.upload_mbps * 1_000_000)
        )
        before["download_weights"] = ceil(
            workload.weights_bytes * 8 / (runtime.download_mbps * 1_000_000)
        )
        transfer_cost = runtime.transfer_microusd
    before["verify_weights"] = runtime.verify_seconds
    phases = {
        **before,
        **productive,
        "collect": runtime.collect_seconds,
    }
    if broad and isinstance(runtime, VastEstimate):
        phases["intervention_reserve"] = runtime.intervention_seconds
    phases["close"] = runtime.close_seconds
    seconds = sum(phases.values())
    gpu_seconds = sum(productive.values())
    stages = {
        stage: {
            "seconds": duration,
            "microusd": ceil(duration * runtime.hourly_microusd / 3600),
        }
        for stage, duration in phases.items()
    }
    if isinstance(runtime, VastEstimate):
        stages["transfer_fees"] = {"seconds": 0, "microusd": transfer_cost}
    runtime_cost = sum(stage["microusd"] for stage in stages.values())
    if broad:
        for stage in ("review", "independent_review"):
            stages[stage] = {
                "seconds": limits.review_seconds // 2,
                "microusd": limits.review_microusd // 2,
            }
    else:
        stages["reviews"] = {
            "seconds": limits.review_seconds,
            "microusd": limits.review_microusd,
        }
    total_cost = runtime_cost + limits.review_microusd
    wall_seconds = seconds + limits.review_seconds
    blockers = []
    if wall_seconds > limits.max_wall_seconds:
        blockers.append("wall_time")
    if target == "vast":
        # Reserve the full permitted lease even if the estimate assumes early release.
        lease_ceiling = (
            ceil(limits.max_vast_seconds * runtime.hourly_microusd / 3600)
            + transfer_cost
        )
        if seconds > limits.max_vast_seconds:
            blockers.append("vast_time")
        if (
            max_hourly_microusd is not None
            and runtime.hourly_microusd > max_hourly_microusd
        ):
            blockers.append("vast_hourly_budget")
        if lease_ceiling > limits.max_vast_microusd:
            blockers.append("vast_budget")
        if lease_ceiling + limits.review_microusd > limits.max_total_microusd:
            blockers.append("total_budget")
        if 2 * gpu_seconds <= seconds:
            blockers.append("vast_useful_time_not_majority")
    elif total_cost > limits.max_total_microusd:
        blockers.append("total_budget")
    option = {
        "stages": stages,
        "workload_seconds": gpu_seconds,
        "runtime_seconds": seconds,
        "wall_seconds": wall_seconds,
        "total_microusd": total_cost,
        "qualified": runtime.qualified,
        "evidence": runtime.evidence,
        "blockers": blockers,
    }
    if broad and target == "vast":
        option["lease_reservation_seconds"] = limits.max_vast_seconds
        option["lease_reservation_microusd"] = lease_ceiling
        option["total_reservation_microusd"] = lease_ceiling + limits.review_microusd
        option["lease_margin_seconds"] = limits.max_vast_seconds - seconds
        # Base and control are generated together, candidate separately.
        tail = phases["collect"] + phases["close"] + phases["intervention_reserve"]
        candidate = tail + productive["generate_dev"] // 3
        control = (
            candidate
            + productive["train_candidate"]
            + 2 * productive["generate_dev"] // 3
        )
        option["required_seconds"] = {
            "nf4": control + productive["train_control"] + productive["baseline_nf4"],
            "control.train": control + productive["train_control"],
            "control.dev": control,
            "candidate.train": candidate + productive["train_candidate"],
            "candidate.dev": candidate,
        }
    return option


def _choose(options: dict, *, qualified_only: bool) -> Target | None:
    feasible = {
        target: estimate
        for target, estimate in options.items()
        if not estimate["blockers"] and (estimate["qualified"] or not qualified_only)
    }
    local, vast = feasible.get("local"), feasible.get("vast")
    if vast is not None and (
        local is None or vast["wall_seconds"] < local["wall_seconds"]
    ):
        return "vast"
    return "local" if local is not None else None


def decide(
    workload: Workload, limits: Estimates, *, max_hourly_microusd: int | None = None
) -> dict:
    options = {
        target: _option(
            target, runtime, workload, limits, max_hourly_microusd=max_hourly_microusd
        )
        for target, runtime in (("local", limits.local), ("vast", limits.vast))
        if runtime is not None
    }
    target = _choose(options, qualified_only=True)
    return {
        "schema_version": 1,
        "target": target,
        "scenario_target": _choose(options, qualified_only=False),
        "status": "selected" if target else "no_qualified_feasible_target",
        "options": options,
        "execution_authorized": False,
    }


def campaign_windows(root: Path, policy: dict) -> dict:
    return campaign_option(root, policy)["required_seconds"]


def campaign_option(root: Path, policy: dict) -> dict:
    """Bind the approved DEV96 workload to the lease before provisioning."""
    estimates = policy["execution_estimates"]
    plan = plan_pilot(root, estimates)
    option = plan["options"]["vast"]
    conditional = policy.get("performance_mode") == "same_lease_v1"
    if (
        (
            plan["target"] != "vast"
            and not (
                conditional
                and plan["target"] is None
                and plan["scenario_target"] == "vast"
                and plan.get("lease_count") == 1
                and plan.get("weight_downloads_per_lease") == 1
                and not option["blockers"]
                and not option["qualified"]
            )
        )
        or plan["probe_manifest_sha256"] != policy["probe_sha256"]
        or option["lease_reservation_seconds"] != policy["seconds"]
        or option["lease_reservation_microusd"] > policy["max_cost_microusd"]
        or option["stages"]["review"]["seconds"] != policy["review_seconds"]
        or option["stages"]["review"]["microusd"] != policy["review_microusd"]
        or option["stages"]["collect"]["seconds"] < policy["collection_reserve_seconds"]
        or option["stages"]["intervention_reserve"]["seconds"]
        < policy.get("intervention_seconds", 60)
    ):
        raise ValueError("campaign_gemma_execution_window_invalid")
    if conditional:
        stages = option["stages"]
        option["performance_basis"] = {
            **{
                k: plan["workload"][k]
                for k in (
                    "probe_turns",
                    "dev_turns",
                    "control_updates",
                    "candidate_updates",
                )
            },
            "turn": estimates["vast"]["seconds_per_turn"],
            "update": estimates["vast"]["seconds_per_update"],
            "reserve": sum(
                stages[k]["seconds"]
                for k in ("close", "collect", "intervention_reserve")
            ),
            "probe_sha256": policy["probe_sha256"],
        }
    return option


def plan_pilot(root: Path, input_estimates: dict) -> dict:
    preflight = read(root / "preflight.json")
    weights = read(root / "weights.json")
    if "nf4_manifest_sha256" in preflight:
        return _plan_dev96(root, preflight, weights, input_estimates)
    if (preflight["model"], preflight["revision"]) != (
        weights["model"],
        weights["revision"],
    ):
        raise ValueError("execution_plan_model_mismatch")
    workload = Workload(
        weights_bytes=sum(item["bytes"] for item in weights["files"].values()),
        bundle_bytes=sum(
            preflight["bundles"][arm]["bytes"] for arm in ("control", "candidate")
        ),
        dev_turns=preflight["dev"]["turns"],
        control_updates=preflight["dose"]["control"]["updates"],
        candidate_updates=preflight["dose"]["candidate"]["updates"],
    )
    pilot_workload = {
        key: value for key, value in vars(workload).items() if value is not None
    }
    if any(type(value) is not int or value <= 0 for value in pilot_workload.values()):
        raise ValueError("execution_plan_workload_invalid")
    limits = Estimates.model_validate(input_estimates)
    if (
        limits.max_total_microusd > preflight["budget"]["ceiling_microusd"]
        or limits.max_vast_microusd > preflight["budget"]["vast_lease_microusd"]
        or limits.review_microusd
        < 2 * preflight["budget"]["each_of_two_reviews_microusd"]
    ):
        raise ValueError("execution_plan_pilot_budget_mismatch")
    return {
        **decide(workload, limits),
        "workload": pilot_workload,
        "model": weights["model"],
        "revision": weights["revision"],
        "preflight_sha256": fingerprint(preflight),
        "weights_manifest_sha256": fingerprint(weights),
        "estimates_sha256": fingerprint(input_estimates),
    }


def _plan_dev96(
    root: Path, preflight: dict, weights: dict, input_estimates: dict
) -> dict:
    from venom_module_academy.services.training_experiments.gemma_vast_executor import (
        LOCAL_GUARD_CLOSE_SECONDS,
        LOCAL_GUARD_MAX_LEASE_SECONDS,
        _check_limits,
    )

    from . import gemma_conversation_compare as compare
    from . import gemma_dev96 as dev96
    from . import gemma_vast_baseline as baseline
    from .gemma_vast_campaign import sha256

    pair = read(root / "pair.json")
    cases, panel_hash = compare.read_panel(root / "dev.json")
    probe, request = baseline.prepare(root / "nf4", preflight["nf4_manifest_sha256"])
    dev96.validate(cases)
    if (
        sha256(root / "pair.json") != preflight["pair_sha256"]
        or panel_hash != preflight["dev_sha256"]
        or panel_hash != pair["panel_sha256"]["dev"]
        or pair["focus"] != dev96.TARGET
        or pair["exposure"] != preflight["exposure"]
        or weights != request["weights"]
        or any(pair["model"][key] != weights[key] for key in ("model", "revision"))
        or not dev96.disjoint(probe, cases)
    ):
        raise ValueError("execution_plan_dev96_inputs_changed")
    bundles = preflight["bundles"]
    for arm in ("control", "candidate"):
        path = root / arm / "input.zip"
        if (
            sha256(path) != bundles[arm]["sha256"]
            or path.stat().st_size != bundles[arm]["bytes"]
        ):
            raise ValueError("execution_plan_bundle_changed")
    workload = Workload(
        weights_bytes=sum(item["bytes"] for item in weights["files"].values()),
        bundle_bytes=sum(bundles[arm]["bytes"] for arm in ("control", "candidate")),
        dev_turns=sum(len(case["turns"]) for case in cases),
        control_updates=pair["exposure"]["control"]["updates"],
        candidate_updates=pair["exposure"]["candidate"]["updates"],
        probe_turns=sum(len(case["turns"]) for case in probe),
    )
    limits = Estimates.model_validate(input_estimates)
    probe_limits = read(root / "nf4" / "campaign.json")["limits_microusd"]
    if (
        limits.max_total_microusd > pair["competence"]["max_microusd"]
        or limits.max_vast_microusd > probe_limits["lease"]
        or limits.review_microusd != probe_limits["reviews"]
        or limits.review_seconds % 2
    ):
        raise ValueError("execution_plan_dev96_budget_mismatch")
    lease_seconds = min(
        limits.max_vast_seconds,
        LOCAL_GUARD_MAX_LEASE_SECONDS,
        limits.max_wall_seconds - limits.review_seconds,
    )
    if limits.vast is not None:
        if lease_seconds <= LOCAL_GUARD_CLOSE_SECONDS:
            raise ValueError("execution_plan_dev96_lease_window")
        _check_limits(
            {
                "seconds": lease_seconds,
                "review_seconds": limits.review_seconds // 2,
                "max_cost_microusd": limits.max_vast_microusd,
                "review_microusd": probe_limits["per_review"],
                "max_hourly_microusd": probe_limits["hourly"],
            },
            limits.max_wall_seconds,
            limits.max_total_microusd,
            1,
        )
        vast = limits.vast.model_copy(
            update={
                "close_seconds": max(
                    limits.vast.close_seconds, LOCAL_GUARD_CLOSE_SECONDS
                )
            }
        )
        limits = limits.model_copy(
            update={"vast": vast, "max_vast_seconds": lease_seconds}
        )
    return {
        **decide(workload, limits, max_hourly_microusd=probe_limits["hourly"]),
        "workload": vars(workload),
        "lease_count": 1,
        "weight_downloads_per_lease": 1,
        "review_waves": 2,
        "model": weights["model"],
        "revision": weights["revision"],
        "panel_sha256": panel_hash,
        "pair_sha256": preflight["pair_sha256"],
        "probe_manifest_sha256": preflight["nf4_manifest_sha256"],
        "estimates_sha256": fingerprint(input_estimates),
    }
