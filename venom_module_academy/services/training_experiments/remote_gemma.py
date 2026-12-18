"""Gemma pair controller. Only the supervisor can issue a provider operation."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import re
import json
from pathlib import Path
from typing import Callable, Literal, Protocol

import httpx
from pydantic import BaseModel, ConfigDict, Field
from venom_module_academy.services.remote_training.lifecycle import (
    atomic_json,
    file_lock,
)
from venom_module_academy.services.remote_training.paths import operator_path
from venom_module_academy.training.scripts.academy import (
    gemma_competence as competence,
    gemma_conversation_compare as compare,
    gemma_dev96 as dev96,
    gemma_review_qualification as qualification,
)

from . import gemma_accounting
from . import gemma_pair_review as reviews
from .campaign_schema import CampaignId, Digest
from .retention import file_fingerprint, fingerprint, read_object

ARMS = ("control", "candidate")


class GemmaSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    program: Literal["gemma_pair_v1"]
    campaign_id: CampaignId
    max_seconds: int = Field(ge=1, le=604800)
    max_cost_microusd: int = Field(ge=1, le=1_000_000_000)


class Receipt(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    operation_id: Digest
    resource_id: CampaignId
    cost_microusd: int = Field(ge=0)
    review_sha256: Digest | None = None


class NotSubmitted(ValueError):
    """The journal proves that no paid request was accepted."""


class Executor(Protocol):
    """Submit once. Reconcile is read-only. Collect and release are idempotent.

    Run operations own one bounded attempt. Collect writes sealed generation
    folders (base with control), review writes the standard receipt directory.
    Providers must enforce the operation's remaining budget and deadline.
    """

    review_cache: Path

    def submit(self, intent: dict, directory: Path) -> dict | None: ...
    def reconcile(self, intent: dict, directory: Path) -> dict | None: ...
    def collect(self, intent: dict, receipt: dict, directory: Path) -> bool | None: ...
    def release(self, intent: dict, receipt: dict, directory: Path) -> dict | None: ...


def inputs(directory: Path) -> Path:
    return operator_path(directory.parents[2] / "gemma-remote" / directory.name)


def _pins(root: Path, source: dict) -> dict:
    pair = read_object(root / "pair.json")
    cases, panel = compare.read_panel(root / "dev.json")
    rubric = file_fingerprint(root / "rubric.md")
    process = "process_archives" in source
    if process:
        from .gemma_process_qualification import campaign_proof

        if (
            pair.get("focus") != dev96.TARGET
            or pair.get("competence", {}).get("target") != dev96.TARGET
            or source.get("independent_review_ready") is not True
        ):
            raise ValueError("campaign_gemma_process_policy")
        registered = campaign_proof(root)
    else:
        registered = read_object(root / "qualification.json")
        assessment = qualification.verify(
            registered,
            {
                "panel_sha256": panel,
                "rubric_sha256": rubric,
                "case_families": {case["id"]: case["family_id"] for case in cases},
            },
            exact_turns=pair.get("focus") == dev96.TARGET,
        )
        if not assessment["qualified"]:
            raise ValueError("campaign_gemma_unqualified")
    if (
        pair["kind"] != "gemma_program_pair"
        or pair["panel_sha256"]["dev"] != panel
        or pair["holdout_available_to_training"] is not False
        or not re.fullmatch("[0-9a-f]{40}", pair["parent"])
        or any(
            not qualification.is_sha(pair["inputs"][a]["encoding_identity"])
            or type(pair["exposure"][a]["updates"]) is not int
            or not 1 <= pair["exposure"][a]["updates"] <= 256
            for a in ARMS
        )
        or pair["parent"] != pair["model"]["revision"]
        or pair["model"]["model"] != "google/gemma-4-12B-it"
        or pair["inputs"]["control"]["encoding_identity"]
        == pair["inputs"]["candidate"]["encoding_identity"]
        or pair["exposure"]["control"]["updates"]
        != pair["exposure"]["candidate"]["updates"]
    ):
        raise ValueError("campaign_gemma_pair_invalid")
    extra = {}
    if process:
        if (
            registered["panel_sha256"] != panel
            or registered["rubric_sha256"] != rubric
            or {
                case["scope"]
                for case in cases
                if case["family_id"] in source["audit_families"]
            }
            != set(dev96.SCOPES)
        ):
            raise ValueError("campaign_gemma_process_policy")
        extra.update(
            process_sha256=reviews.reviewer.digest(registered),
            reference_message_microusd=reviews.reference_message_budget(
                cases, (root / "rubric.md").read_text()
            ),
        )
    if source.get("vast", {}).get("probe_sha256") and "competence" not in pair:
        raise ValueError("campaign_gemma_competence_missing")
    if "competence" in pair:
        policy = pair["competence"]
        competence.annotated(cases, policy)
        tokens = [pair["exposure"][a]["supervised_tokens"] for a in ARMS]
        try:
            tolerance = Decimal(str(policy["max_supervised_token_difference"]))
        except InvalidOperation as exc:
            raise ValueError("campaign_gemma_competence_invalid") from exc
        if (
            pair["focus"] != policy["target"]
            or not source.get("vast", {}).get("probe_sha256")
            or any(type(n) is not int or n <= 0 for n in tokens)
            or not tolerance.is_finite()
            or not 0 <= tolerance < 1
            or Decimal(max(tokens) - min(tokens)) / max(tokens) > tolerance
        ):
            raise ValueError("campaign_gemma_competence_invalid")
        extra["competence"] = policy
    return {
        **extra,
        **reviews.policy(source, cases, (root / "rubric.md").read_text()),
        "pair_sha256": file_fingerprint(root / "pair.json"),
        "parent": pair["parent"],
        "panel_sha256": panel,
        "rubric_sha256": rubric,
        "qualification_sha256": fingerprint(registered),
        "reviewer_sha256": qualification.reviewer_sha256(),
        "encodings": {a: pair["inputs"][a]["encoding_identity"] for a in ARMS},
        "updates": pair["exposure"]["control"]["updates"],
    }


def plan(directory: Path, spec: GemmaSpec) -> dict:
    root = inputs(directory)
    source = read_object(root / "campaign.json")
    blocked = [
        key
        for key in ("baseline_training_gate_met", "automatic_start")
        if source.get(key) is not True
    ]
    if (
        isinstance(source.get("vast"), dict)
        and qualification.is_sha(source["vast"].get("probe_sha256"))
        and source.get("baseline_training_gate_met") is False
    ):
        blocked.remove("baseline_training_gate_met")
    # Prepared revisions require the standard start(plan_sha256) approval.
    if (
        source.get("manual_plan_approval") is True
        and "process_archives" in source
        and source.get("automatic_start") is False
        and re.fullmatch("dev96-[0-9a-f]{26}", directory.name)
    ):
        if (
            source.get("offer_expires_at")
            and datetime.fromisoformat(source["offer_expires_at"]).tzinfo
        ):
            blocked.remove("automatic_start")
    if source.get("independent_review_ready") is False:
        blocked.append("independent_review_not_ready")
    if source.get("id") != spec.campaign_id:
        blocked.append("campaign_id")
    if source.get("prepared_host") == "pending":
        blocked.append("prepared_host")
    for arm in () if "vast" in source else ARMS:
        expiry = source.get("arms", {}).get(arm, {}).get("plan_expires_at")
        if expiry and datetime.fromisoformat(expiry) <= datetime.now(timezone.utc):
            blocked.append(f"{arm}_offer_expired")
    expected = {
        "request": spec.model_dump(),
        "source_sha256": fingerprint(source),
        "blockers": blocked,
    }
    if source.get("manual_plan_approval") is True:
        expected["prepared_offer_expires_at"] = source.get("offer_expires_at")
    if not blocked:
        try:
            expected.update(_pins(root, source))
            if "vast" in source:
                expected["vast"] = source["vast"]
                expected["lease_scope"] = "campaign_v1"
            reviews.allocate_budget(expected, source)
            if "vast" in source:
                if expected.get("competence", {}).get("target") == dev96.TARGET:
                    from venom_module_academy.training.scripts.academy.gemma_execution_plan import (
                        campaign_option,
                    )

                    option = campaign_option(root, expected["vast"])
                    if pool := expected.get("review_pool"):
                        pool["required_lease_microusd"] = option[
                            "lease_reservation_microusd"
                        ]
                        pool["required_total_microusd"] = option[
                            "lease_reservation_microusd"
                        ] + sum(pool["reserves"].values())
                    expected["required_seconds"] = option["required_seconds"]
                    if "performance_basis" in option:
                        expected["performance_basis"] = option["performance_basis"]
                    expected["lease_forecast"] = {
                        "seconds": option["runtime_seconds"],
                        "model_seconds": option["workload_seconds"],
                        "microusd": sum(
                            row["microusd"]
                            for name, row in option["stages"].items()
                            if name not in ("review", "independent_review")
                        ),
                    }
            for key in ("generation_profile_sha256", "code_sha256"):
                if not qualification.is_sha(source[key]):
                    raise ValueError(key)
                expected[key] = source[key]
        except (KeyError, ValueError, TypeError, AttributeError, OSError) as exc:
            raise ValueError("campaign_gemma_inputs_invalid") from exc
    return expected


def check(directory: Path, state: dict) -> None:
    spec = GemmaSpec.model_validate(state["plan"]["request"])
    if (
        spec.campaign_id != directory.name
        or state["plan"]["blockers"]
        or fingerprint(state["plan"]) != state["plan_sha256"]
        or plan(directory, spec) != state["plan"]
    ):
        raise ValueError("campaign_gemma_plan_blocked")


def generation_digest(directory: Path, policy: dict, config: dict) -> str:
    """Bind unknown VM details to the verified NF4 run, never to a fixture."""
    if policy.get("generation_binding") != "nf4_runtime_v1":
        return compare.fingerprint(config)
    root = directory / "measurement"
    reply = read_object(root / "generation-reply.json")
    proof = read_object(root / "result.json")
    data = reply["data"]
    dynamic = ("runtime", "python", "gpu")
    if (
        reply["complete"] is not True
        or proof["manifest_sha256"] != policy["probe_sha256"]
        or proof["gap_confirmed"] is not True
        or proof["request_sha256"] != reply["request_sha256"]
        or proof["generation_sha256"] != compare.fingerprint(data)
        or any(config[key] != data[key] for key in (*dynamic, "worker", "evaluator"))
    ):
        raise ValueError("campaign_gemma_runtime_changed")
    return compare.fingerprint({k: v for k, v in config.items() if k not in dynamic})


def _generation(directory: Path, state: dict, arm: str) -> dict:
    pins = state["plan"]
    cases, panel = compare.read_panel(inputs(directory) / "dev.json")
    identity, config, _, pending, receipt = compare.inspect_arm(
        directory / arm, cases, panel, base=arm == "base"
    )
    if (
        pending
        or not receipt
        or generation_digest(directory, pins.get("vast", {}), config)
        != pins["generation_profile_sha256"]
        or config["weights"]["revision"] != pins["parent"]
    ):
        raise ValueError("campaign_gemma_generation_invalid")
    evidence = {"seal": receipt["sha256"]}
    if arm != "base":
        binding = compare._adapter_binding(identity)
        if (
            binding["encoding_sha256"] != pins["encodings"][arm]
            or binding["code_sha256"] != pins["code_sha256"]
            or binding["checkpoint_step"] != pins["updates"]
        ):
            raise ValueError("campaign_gemma_training_invalid")
        evidence.update(binding)
    return evidence


def _review_paths(directory: Path):
    root = inputs(directory)
    return (
        root / "dev.json",
        directory / "base",
        [directory / a for a in ARMS],
        root / "rubric.md",
    )


def _comparison(directory: Path, state: dict) -> dict:
    panel, base, adapters, rubric = _review_paths(directory)
    blind, review = directory / "blind", directory / "review"
    comparison = compare.compare(
        panel,
        base,
        adapters,
        blind / "reviewer.json",
        blind / "key.json",
        review / "review.json",
        rubric,
    )
    if comparison["generation_seals"] != {
        a: e["seal"] for a, e in state["evidence"].items()
    }:
        raise ValueError("campaign_gemma_evidence_changed")
    proof = reviews.bind(directory, state, "review", rubric)
    qualification.verify_unblinding(proof, comparison)
    if comparison["review_sha256"] != proof["review_sha256"]:
        raise ValueError("campaign_gemma_review_changed")
    atomic_json(directory / "comparison.json", comparison)
    return comparison


def _evaluate(directory: Path, state: dict) -> dict:
    root = inputs(directory)
    comparison = _comparison(directory, state)
    result = reviews.evaluate(
        directory,
        state,
        comparison,
        root / "rubric.md",
        {}
        if "process_sha256" in state["plan"]
        else read_object(root / "qualification.json"),
    )

    if policy := state["plan"].get("competence"):
        cases = competence.annotated(compare.read_panel(root / "dev.json")[0], policy)
        generations = {
            arm: [
                read_object(directory / arm / (c["id"] + ".json"))["turns"]
                for c in cases
            ]
            for arm in ("base", *ARMS)
        }
        if policy["target"] == dev96.TARGET:
            probe = state["receipts"].get("control", {}).get("probe")
            if not probe or probe.get("gap_confirmed") is not True:
                raise ValueError("campaign_gemma_probe_missing")
            result["competence"] = dev96.evaluate(
                cases,
                generations,
                policy,
                reviews.scored_arms(comparison, result),
                probe=probe,
                adjudicated=result.get("arbitration", {}).get("applied", ()),
            )
        else:
            result["competence"] = competence.evaluate(
                cases, generations, policy, comparison["arms"]
            )
    return result


def _operation(
    directory: Path,
    state: dict,
    provider: Executor,
    name: str,
    clock: Callable[[], float],
) -> None:
    intent = state["intents"].get(name)
    if intent is None:
        check(directory, state)
        remaining = (
            state["plan"]["request"]["max_cost_microusd"] - state["cost_microusd"]
        )
        if remaining <= 0:
            raise ValueError("campaign_gemma_budget_exhausted")
        review_fields = {}
        if name == "review":
            compare.prepare_blind(*_review_paths(directory), directory / "blind")
            if read_object(directory / "blind/manifest.json") != compare._review_intent(
                state["plan"]["panel_sha256"],
                state["plan"]["rubric_sha256"],
                {a: e["seal"] for a, e in state["evidence"].items()},
            ):
                raise ValueError("campaign_gemma_evidence_changed")
            review_fields = reviews.prepare(directory, state, name)
        elif name == "independent":
            review_fields = reviews.prepare(
                directory, state, name, _comparison(directory, state)
            )
        deadline = state["deadline_at"]
        if name in reviews.REVIEWS and "vast" in state["plan"]:
            policy = state["plan"]["vast"]
            remaining = reviews.review_limit(state, name, remaining)
            reserve = policy["review_seconds"] if name == "review" else 0
            started = clock()
            deadline = min(deadline - reserve, started + policy["review_seconds"])
            if deadline <= started:
                raise ValueError("campaign_gemma_deadline")
        with file_lock(directory / ".stop.lock"):
            if (directory / "stop.json").exists():
                state.update(stop_requested=True, next_step="report")
                return
            intent = {
                **review_fields,
                "operation_id": fingerprint([state["plan_sha256"], name, 1]),
                "run_id": f"{directory.name}-{name}",
                "attempt": 1,
                "name": name,
                "plan_sha256": state["plan_sha256"],
                "deadline_at": deadline,
                "max_cost_microusd": remaining,
            }
            state["intents"][name] = intent
            state["billing"] = "pending"
            if name in ARMS:
                state["cleanup"] = {"state": "pending", "arm": name}
            atomic_json(directory / "state.json", state)
        if name in reviews.REVIEWS:
            reply = reviews.run(
                intent,
                directory,
                inputs(directory) / "rubric.md",
                cache_root=provider.review_cache,
                clock=clock,
            )
        else:
            reply = provider.submit(intent, directory)
    elif name in reviews.REVIEWS:
        if (
            intent.get("review_workers", 1) > 1
            and not state["stop_requested"]
            and not state.get("failure")
            and clock() < intent["deadline_at"]
            and not (directory / name / "review.json").exists()
        ):
            try:
                check(directory, state)
            except OSError:
                state["error"] = "campaign_gemma_review_plan_unreadable"
                return
            reply = reviews.run(
                intent,
                directory,
                inputs(directory) / "rubric.md",
                cache_root=provider.review_cache,
                clock=clock,
            )
        elif (
            intent.get("review_workers", 1) > 1
            and not (directory / name / "review.json").exists()
        ):
            try:
                reply = reviews.reconcile_interrupted(intent, directory)
            except OSError:
                state["error"] = "campaign_gemma_receipt_pending"
                return
        else:
            reply = reviews.recover(intent, directory)
    else:
        reply = provider.reconcile(intent, directory)
    if reply is None:
        state["error"] = "campaign_gemma_receipt_pending"
        return
    receipt = Receipt.model_validate(reply)
    if receipt.operation_id != intent["operation_id"]:
        raise ValueError("campaign_gemma_receipt_mismatch")
    state["receipts"][name] = receipt.model_dump(exclude_none=True)
    state["cost_microusd"] += receipt.cost_microusd
    state["billing"] = "reserved" if "vast" in state["plan"] else "settled"
    state["result"] = None
    state["error"] = None
    if receipt.cost_microusd > intent["max_cost_microusd"]:
        state["failure"] = "campaign_gemma_budget_exceeded"
    state["next_step"] = {"review": "independent", "independent": "decide"}.get(
        name, "collect"
    )


def _collect(directory: Path, state: dict, provider: Executor) -> None:
    arm = state["cleanup"]["arm"]
    if (
        provider.collect(state["intents"][arm], state["receipts"][arm], directory)
        is False
    ):
        return
    if state["plan"].get("lease_scope") == "campaign_v1":
        receipt = state["receipts"][arm]
        if receipt.get("probe", {}).get("gap_confirmed") is False:
            probe = receipt["probe"]
            unclear = any(
                r["origin"] not in ("pass", "model")
                and probe.get("target") in {r["skill"], dev96.TARGET}
                for r in (probe.get("competence") or {}).get("evidence", [])
            )
            state.update(
                status="cleanup_pending",
                next_step="release",
                error=None,
                result={
                    "status": "unresolved" if unclear else "gap_not_confirmed",
                    "next_step": "keep_parent",
                    "activation_authorized": False,
                },
            )
            return
        names = ("base", "control", "candidate")
    else:
        names = ("base", "control") if arm == "control" else ("candidate",)
    for name in names:
        state["evidence"][name] = _generation(directory, state, name)
    state.update(status="cleanup_pending", next_step="release", error=None)


def _release(directory: Path, state: dict, provider: Executor) -> None:
    arm = state["cleanup"]["arm"]
    receipt = state["receipts"][arm]
    charges = provider.release(state["intents"][arm], receipt, directory)
    if charges is not None:
        receipt["charges"] = charges
        billed = charges["billed_microusd"]
        if billed is not None and billed > receipt["cost_microusd"]:
            state["cost_microusd"] += billed - receipt["cost_microusd"]
            state["failure"] = "campaign_gemma_budget_exceeded"
    state["receipts"][arm]["released"] = True
    state["cleanup"] = {"state": "released"}
    step = "candidate" if arm == "control" else "review"
    if state["plan"].get("lease_scope") == "campaign_v1":
        step = "report" if state["result"] else "review"
    state.update(status="running", next_step=step, error=None)


def _refresh_charges(directory: Path, state: dict, provider: Executor) -> None:
    if not hasattr(provider, "refresh_charges"):
        return
    for name, receipt in state["receipts"].items():
        if (
            "charges" not in receipt
            or receipt["charges"]["billing_status"] == "provisional"
        ):
            continue
        try:
            charges = provider.refresh_charges(state["intents"][name], directory)
        except (httpx.HTTPError, OSError, RuntimeError, ValueError):
            continue
        if charges is None:
            continue
        receipt["charges"] = charges
        if (charges["billed_microusd"] or 0) > receipt["cost_microusd"]:
            state["failure"] = "campaign_gemma_budget_exceeded"


def _transfer_observed(directory):
    """Sum per-bootstrap high water marks, never infer provider billing."""
    try:
        assignment = read_object(directory / "vast/control/assignment.json")
        key = assignment["binding"]["plan_id"]
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", key):
            return None
        uploaded = completed = current = reused = attempts = 0
        with operator_path(directory / (key + ".log")).open() as stream:
            for line in stream:
                row = json.loads(line)
                if row["stage"] == "upload-start":
                    attempts += 1
                    uploaded += row["payload_bytes"]
                    completed += current
                    current = reused = 0
                elif row["stage"].startswith("weights-"):
                    current = max(current, row.get("downloaded_bytes", 0))
                    reused = max(reused, row.get("reused_bytes", 0))
        return dict(
            bootstrap_uploads=attempts,
            staging_planned_bytes=uploaded,
            downloaded_bytes=completed + current,
            last_reused_bytes=reused,
        )
    except (OSError, ValueError, TypeError, AttributeError, KeyError, RecursionError):
        return None


def _report(directory: Path, state: dict, now: float) -> None:
    outcome = state.get("failure") or ("stopped" if state["stop_requested"] else None)
    if outcome:
        state["result"] = {"status": outcome, "activation_authorized": False}
    rentals = [r for r in state["receipts"].values() if "charges" in r]
    if rentals:
        if state["billing"] != "pending":
            state["billing"] = (
                "provisional"
                if all(
                    r["charges"]["billing_status"] == "provisional"
                    and r["charges"]["billed_microusd"] is not None
                    for r in rentals
                )
                else "pending"
            )
        state.setdefault("reserved_microusd", state["cost_microusd"])
        state["cost_microusd"] = sum(
            (r["charges"]["billed_microusd"] or 0)
            if "charges" in r
            else r["cost_microusd"]
            for r in state["receipts"].values()
        )
    if "competence" in (state["result"] or {}):
        competence.conclude(
            state["result"],
            state["plan"]["competence"],
            state["cost_microusd"],
            now - state["started_at"],
            state["billing"],
        )
        reviews.finalize_impact(
            state["result"],
            state["plan"]["competence"],
            state["cost_microusd"],
            now - state["started_at"],
            state["billing"],
        )
    report = {
        key: state[key]
        for key in (
            "campaign_id",
            "plan_sha256",
            "plan",
            "intents",
            "receipts",
            "cost_microusd",
            "billing",
            "cleanup",
            "evidence",
            "result",
        )
    }
    if rentals:
        report["reserved_microusd"] = state["reserved_microusd"]
    if (directory / "window-stop.json").exists():
        report["window_stop"] = read_object(directory / "window-stop.json")
    if (directory / "transfer-plan.json").exists():
        report["transfer_plan"] = read_object(directory / "transfer-plan.json")
        report["transfer_observed"] = _transfer_observed(directory)
    if rentals and state["plan"].get("lease_scope") == "campaign_v1":
        report["lease_accounting"] = gemma_accounting.summarize(
            directory,
            state["plan"],
            rentals[0]["charges"],
            probe_only=rentals[0].get("probe", {}).get("gap_confirmed") is False,
        )
    atomic_json(directory / "report.json", report)
    state.update(
        status="completed",
        next_step=None,
        error=state.get("failure") or state["error"],
        report_sha256=file_fingerprint(directory / "report.json"),
    )


def tick(
    directory: Path, state: dict, provider: Executor | None, clock: Callable[[], float]
) -> None:
    if provider is None:
        state["error"] = "campaign_gemma_executor_unavailable"
        return
    if hasattr(provider, "approved") and not provider.approved(state):
        # A revoked grant must not strand a previously submitted lease.
        state["stop_requested"] = True
        state.setdefault("failure", "campaign_gemma_vast_not_approved")
        with file_lock(directory / ".stop.lock"):
            if not (directory / "stop.json").exists():
                atomic_json(directory / "stop.json", {"requested_at": clock()})
    step = state["next_step"]
    if clock() >= state["deadline_at"] and step != "report":
        state.setdefault("failure", "campaign_gemma_deadline")
    ending = state["stop_requested"] or state.get("failure")
    pending = state["billing"] == "pending"
    if ending and not pending and step not in ("collect", "release"):
        step = "report"
    try:
        if step == "report":
            _refresh_charges(directory, state, provider)
            _report(directory, state, clock())
        elif step == "collect":
            _collect(directory, state, provider)
        elif step == "release":
            _release(directory, state, provider)
        elif step == "decide":
            check(directory, state)
            state.update(
                result=_evaluate(directory, state),
                next_step="report",
                status="finalizing",
            )
        elif step in (*ARMS, *reviews.REVIEWS):
            state["status"] = "running"
            _operation(directory, state, provider, step, clock)
        else:
            raise ValueError("campaign_gemma_step_invalid")
    except NotSubmitted as exc:
        state.update(
            billing="settled",
            cleanup={"state": "not_created"},
            failure=str(exc),
            status="finalizing",
            next_step="report",
        )
    except (
        httpx.HTTPError,
        OSError,
        RuntimeError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
    ) as exc:
        # Never discard an outstanding intent or claim an unconfirmed release.
        reason = str(exc)
        state["error"] = (
            reason
            if reason.startswith("campaign_gemma_") and reason.isidentifier()
            else "campaign_gemma_operation_failed"
        )
        if step in reviews.REVIEWS and state["billing"] == "pending":
            if pending:
                # Receipt reconciliation failed. Preserve the outstanding billing intent.
                state.update(status="finalizing", next_step="report")
            state["error"] = "campaign_gemma_review_reconciliation_required"
            state["result"] = {
                "status": "unresolved",
                "next_step": "keep_parent",
                "activation_authorized": False,
                "reasons": [state["error"]],
            }
            return
        if step == "release" or state["billing"] == "pending":
            return
        if (
            step == "collect"
            and isinstance(exc, (OSError, RuntimeError))
            and not ending
        ):
            return
        if step in (*reviews.REVIEWS, "decide"):
            state.update(
                result={
                    "status": "unresolved",
                    "next_step": "keep_parent",
                    "activation_authorized": False,
                    "reasons": [state["error"]],
                },
                status="finalizing",
                next_step="report",
            )
            return
        state.setdefault("failure", state["error"])
        if step == "collect":
            state.update(status="cleanup_pending", next_step="release")
        else:
            state.update(status="finalizing", next_step="report")
