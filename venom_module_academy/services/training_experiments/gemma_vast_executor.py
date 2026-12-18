"""One temporary Vast lease per campaign, with independent training runs."""

from __future__ import annotations

import json
import math
from zipfile import BadZipFile
import os
import secrets
import subprocess
import threading
import time
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from venom_core.infrastructure.providers.vast.models import WorkloadProfile, now
from venom_module_academy.services.remote_training.lifecycle import (
    atomic_json,
    file_lock,
)
from venom_module_academy.services.remote_training.paths import operator_path
from venom_module_academy.training.scripts.academy import (
    gemma_conversation_compare as compare,
    gemma_dev96 as dev96,
    gemma_vast_baseline as baseline,
    gemma_vast_campaign as worker,
    gemma_vast_lease as lease,
    vast_quote,
)

from . import remote_gemma as controller
from .gemma_supervision import Supervisor
from .remote_text_vast import _CLEANUP_RESERVE_SECONDS
from .retention import file_fingerprint, fingerprint, read_object

_ERROR = "campaign_gemma_vast_invalid"
_MILLION = Decimal(1_000_000)
LOCAL_GUARD_CLOSE_SECONDS = 340
LOCAL_GUARD_MAX_LEASE_SECONDS = 3775


def _require(condition, code=_ERROR):
    if not condition:
        raise ValueError(code)


def _guard(action, assignment):
    """Trusted operator integration. Never execute commands supplied in a campaign."""
    command = os.environ.get("ACADEMY_GEMMA_GUARD", "")
    _require(Path(command).is_absolute(), "campaign_gemma_guard_missing")
    request = {
        "nonce": secrets.token_hex(16),
        "action": action,
        "assignment": assignment,
    }
    try:
        process = subprocess.run(
            [command],
            input=json.dumps(request).encode(),
            capture_output=True,
            check=True,
            timeout=20,
            env={"PATH": "/usr/bin:/bin"},
        )
        reply = json.loads(process.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        raise ValueError("campaign_gemma_guard_unavailable") from None
    _require(
        isinstance(reply, dict)
        and reply.get("request_sha256") == fingerprint(request)
        and reply.get("independent") is True
        and reply.get("confirmed") is True,
        "campaign_gemma_guard_unconfirmed",
    )
    return reply


def _config(directory, name, policy):
    root = controller.inputs(directory)
    cfg = {
        key: policy[key]
        for key in (
            "commit",
            "seconds",
            "collection_reserve_seconds",
            "max_cost_microusd",
            "context",
            "max_new_tokens",
            "system",
            "seed",
        )
    }
    cfg.update(
        academy_module=True,
        program_arm=name,
        campaign_id=directory.name,
        remote_release=True,
        destroy_after_collection=True,
        review_usd=str(Decimal(policy["review_microusd"]) / _MILLION),
    )
    for key, filename in {
        "panel": "dev.json",
        "rubric": "rubric.md",
        "program_pair": "pair.json",
        "weights": "weights.json",
        "bundle": name + ".zip",
    }.items():
        path = operator_path(root / filename)
        cfg[key] = str(path)
        cfg[key + "_sha256"] = file_fingerprint(path)
    _require(
        policy["bundles"][name] == cfg["bundle_sha256"]
        and policy["weights_sha256"] == cfg["weights_sha256"]
    )
    return cfg


def _check_stage(stage, policy):
    from .gemma_vast_local import STAGING_FILES

    paths = [operator_path(stage / name) for name in STAGING_FILES]
    checksums = {path.name: file_fingerprint(path) for path in paths}
    _require(
        fingerprint(checksums) == policy.get("staging_sha256")
        and checksums["weights.json"] == policy["weights_sha256"]
        and checksums["bootstrap.sh"]
        == file_fingerprint(
            Path(worker.__file__).parents[1] / "remote_training_host/gemma_bootstrap.sh"
        ),
        "campaign_gemma_staging_changed",
    )
    return sum(path.stat().st_size for path in paths)


def _transfer_budget(weights, bundles, staged, profile):
    sizes = [item["bytes"] for item in weights.get("files", {}).values()]
    _require(all(type(n) is int and n > 0 for n in sizes))
    _require(
        sum(sizes) <= profile.download_gb * 1000000000
        and bundles + staged <= profile.upload_gb * 1000000000,
        "campaign_gemma_transfer_limit",
    )
    return dict(weights_bytes=sum(sizes), bundles_bytes=bundles, staging_bytes=staged)


def _output(directory, intent):
    return operator_path(directory / "vast" / intent["name"])


def _saved(output, intent):
    record = read_object(output / "assignment.json")
    _require(
        record["operation_id"] == intent["operation_id"]
        and record["plan_sha256"] == intent["plan_sha256"]
    )
    return record


def _check_limits(policy, seconds, cost, count):
    for key in (
        "seconds",
        "review_seconds",
        "max_cost_microusd",
        "review_microusd",
        "max_hourly_microusd",
    ):
        _require(type(policy[key]) is int and policy[key] > 0)
    _require(
        count * policy["seconds"] + 2 * policy["review_seconds"] <= seconds
        and count * policy["max_cost_microusd"] + 2 * policy["review_microusd"] <= cost,
        "campaign_gemma_vast_reserve",
    )


def _latest_starts(directory, output, plan, deadline):
    # Existing intents can only be reconciled by the worker. They must not
    # consume a second full stage allowance after controller restart.
    starts = {}
    for stage, seconds in plan.get("required_seconds", {}).items():
        if stage == "nf4":
            intent = directory / "measurement/generation-intent.json"
        else:
            arm, operation = stage.split(".")
            filename = (
                "train-intent.json"
                if operation == "train"
                else "generation-intent.json"
            )
            intent = output.parent / arm / filename
        if not intent.exists():
            starts[stage] = deadline - seconds
    return starts


def measured_window(root, stage, basis):
    """Tighten only future starts. Never cancel work or extend a deadline."""
    from .gemma_accounting import _model_time

    order = ("control.train", "control.dev", "candidate.train", "candidate.dev")
    if stage not in order:
        raise ValueError("unexpected_measurement_stage")
    index = order.index(stage)
    samples = {}

    def rate(name, count):
        value = _model_time(root, name)
        if value <= 0:
            raise ValueError("missing_model_time")
        samples[name] = value / count
        return samples[name]

    probe = read_object(root / "measurement/result.json")
    reply = read_object(root / "measurement/generation-reply.json")
    if (
        probe["manifest_sha256"] != basis["probe_sha256"]
        or probe["gap_confirmed"] is not True
        or probe["generation_sha256"] != reply["sha256"]
        or probe["request_sha256"] != reply["request_sha256"]
    ):
        raise ValueError("measurement_binding_changed")
    turn = max(basis["turn"], rate("nf4", basis["probe_turns"]))
    update = basis["update"]
    if index >= 1:
        update = max(update, rate("control.train", basis["control_updates"]))
    if index >= 2:
        turn = max(turn, rate("control.dev", 2 * basis["dev_turns"]))
    remaining = (
        basis["control_updates"] * update,
        2 * basis["dev_turns"] * turn,
        basis["candidate_updates"] * update,
        basis["dev_turns"] * turn,
    )
    required = math.ceil(sum(remaining[index:]) + basis["reserve"])
    if required <= 0:
        raise ValueError("invalid_measured_window")
    return dict(
        stage=stage,
        observed_seconds_per_unit=samples,
        required_seconds=required,
        reserve_seconds=basis["reserve"],
    )


def measured_start(root, stage, basis, deadline):
    try:
        report = measured_window(root, stage, basis)
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        OverflowError,
        ArithmeticError,
        BadZipFile,
    ) as exc:
        atomic_json(
            root / "window-stop.json",
            dict(stage=stage, reason="unverified_performance"),
        )
        raise ValueError("campaign_gemma_window_exhausted") from exc
    latest = deadline - report["required_seconds"]
    atomic_json(root / f"performance-{stage}.json", dict(**report, latest_start=latest))
    return latest


class VastExecutor:
    def __init__(self, rental, root, *, guard=_guard, clock=time.time):
        self.rental = rental
        self.review_cache = root / "gemma-review-cache"
        self.guard = guard
        self.clock = clock

    def _guard_for(self, directory):
        if self.guard is not _guard:
            return self.guard
        from .gemma_vast_local import LocalGuard

        return LocalGuard(
            self.rental, controller.inputs(directory) / "staging", run_root=directory
        )

    def approved(self, state):
        return os.environ.get("ACADEMY_GEMMA_APPROVED_PLAN") == state["plan_sha256"]

    def authorize(self, directory, state):
        _require(
            self.approved(state),
            "campaign_gemma_vast_not_approved",
        )
        _require(
            isinstance(state["plan"].get("vast"), dict), "campaign_gemma_policy_missing"
        )
        policy = state["plan"]["vast"]
        controller.reviews.check_provider_limits(state["plan"])
        request = state["plan"]["request"]
        _check_limits(policy, request["max_seconds"], request["max_cost_microusd"], 1)
        profile = WorkloadProfile.model_validate(policy["profile"])
        _require(
            profile.duration_minutes * 60 >= policy["seconds"]
            and profile.download_gb > 0
            and profile.upload_gb > 0
            and profile.template_configuration_sha256
        )
        _require(
            len(directory.name) <= 40 and policy["seconds"] > _CLEANUP_RESERVE_SECONDS
        )
        _require(lease._checkout(policy["commit"])[1])
        lease._check_code(policy["commit"])
        _require(state["plan"].get("lease_scope") == "campaign_v1")
        _require(
            type(policy.get("intervention_seconds", 0)) is int
            and 0 <= policy.get("intervention_seconds", 0) <= 300
        )
        runs = set()
        upload_bytes = 0
        for arm in controller.ARMS:
            cfg = _config(directory, arm, policy)
            manifest = worker.validate(cfg)
            _require(
                manifest["identity"]["code_sha256"] == state["plan"]["code_sha256"]
                and Path(cfg["bundle"]).stat().st_size <= profile.upload_gb * 1000000000
            )
            upload_bytes += Path(cfg["bundle"]).stat().st_size
            runs.add(manifest["run_id"])
        _require(len(runs) == 2 and upload_bytes <= profile.upload_gb * 1000000000)
        if "probe_sha256" in policy:
            root = controller.inputs(directory) / "nf4"
            probe_cases, request = baseline.prepare(root, policy["probe_sha256"])
            skills = state["plan"].get("competence")
            _require(
                skills
                and policy["max_cost_microusd"] + 2 * policy["review_microusd"]
                <= skills["max_microusd"],
                "campaign_gemma_competence_budget",
            )
            target = skills["target"]
            manifest = read_object(root / "campaign.json")
            broad = target == dev96.TARGET
            _require(
                manifest["decision"]
                == (dev96.PROBE_DECISION if broad else "competence_v1")
                and manifest["target"] == target,
                "campaign_gemma_probe_target_mismatch",
            )
            if broad:
                cases, _ = compare.read_panel(controller.inputs(directory) / "dev.json")
                _require(
                    dev96.disjoint(probe_cases, cases),
                    "campaign_gemma_probe_dev_overlap",
                )
            _require(
                request["run_id"] not in runs
                and policy["weights_sha256"] == file_fingerprint(root / "weights.json")
                and policy["max_cost_microusd"] <= 1000000
                and policy["max_hourly_microusd"] <= 800000,
                "campaign_gemma_probe_invalid",
            )
        guard = self._guard_for(directory)
        staged = 0
        weights = read_object(controller.inputs(directory) / "weights.json")
        if self.guard is _guard:
            staged = _check_stage(guard.stage, policy)
            _require(
                LOCAL_GUARD_CLOSE_SECONDS
                < policy["seconds"]
                <= LOCAL_GUARD_MAX_LEASE_SECONDS
                and weights.get("files")
            )
        transfer = _transfer_budget(weights, upload_bytes, staged, profile)
        worker._pin(directory / "transfer-plan.json", transfer)
        guard(
            "check", {"plan_sha256": state["plan_sha256"], "commit": policy["commit"]}
        )

    def _plan(self, env, policy, output, campaign_id, *, weights_bytes=0):
        for index in range(2):
            path = output / f"quote-{index}.json"
            try:
                quote = vast_quote.save_plan(
                    env,
                    WorkloadProfile.model_validate(policy["profile"]),
                    path,
                    campaign_id,
                    Decimal(policy["max_hourly_microusd"]) / _MILLION,
                    Decimal(policy["max_cost_microusd"]) / _MILLION,
                    Path(os.environ["ACADEMY_GEMMA_SSH_CONFIG"]),
                    weights_bytes=weights_bytes,
                    history=controller.gemma_accounting.history(output.parents[1])
                    if output.name == "control"
                    else {},
                )
            except ValueError as exc:
                if str(exc) == "rental_plan_expired":
                    continue
                raise
            plan = self.rental._plan(quote["plan_id"])
            _require(
                plan.checksum == quote["plan_sha256"]
                and plan.finish_policy == "destroy"
                and env.journal.record(plan.plan_id).state == "planned"
            )
            if plan.expires_at > now():
                return plan
        raise ValueError("campaign_gemma_offer_expired")

    def submit(self, intent, directory):
        state = read_object(directory / "state.json")
        controller.check(directory, state)
        self.authorize(directory, state)
        policy = state["plan"]["vast"]
        output = _output(directory, intent)
        output.mkdir(parents=True, exist_ok=True, mode=0o700)
        if (output / "assignment.json").exists():
            return self.reconcile(intent, directory)
        _require(intent["name"] == "control", "campaign_gemma_second_lease_denied")
        if pool := state["plan"].get("review_pool"):
            controller.reviews.reviewer.check_review_credit(
                sum(pool["reserves"].values()), self.review_cache
            )
        expiry = state["plan"].get("prepared_offer_expires_at")
        if expiry and datetime.fromisoformat(expiry).timestamp() <= self.clock():
            raise controller.NotSubmitted("campaign_gemma_offer_expired")
        return self._reserve(intent, directory, policy, output, 1)

    def _reserve(self, intent, directory, policy, output, count):
        weights_bytes = (
            read_object(directory / "transfer-plan.json")["weights_bytes"]
            if count is not None
            else 0
        )
        with self.rental._service() as env:
            plan = self._plan(
                env, policy, output, directory.name, weights_bytes=weights_bytes
            )
            assignment = {
                "operation_id": intent["operation_id"],
                "plan_sha256": intent["plan_sha256"],
                "binding": {"campaign_id": directory.name, "plan_id": plan.plan_id},
                "lease_sha256": plan.checksum,
                "commit": policy["commit"],
                "deadline_unix": self.clock() + policy["seconds"],
                "limit": policy["max_cost_microusd"],
                "host_id": plan.assessment.offer["host_id"],
                "machine_id": plan.assessment.offer["machine_id"],
            }
            guard = (self.guard if count is None else self._guard_for(directory))(
                "arm", assignment
            )
            atomic_json(output / "guard.json", {"receipt_sha256": fingerprint(guard)})
            with file_lock(directory / ".stop.lock"):
                _require(
                    not (directory / "stop.json").exists()
                    and self.clock() + _CLEANUP_RESERVE_SECONDS
                    < assignment["deadline_unix"],
                    "campaign_gemma_vast_stopped",
                )
                if count is None:
                    _require(
                        intent["name"] == "probe"
                        and self.approved(intent)
                        and assignment["deadline_unix"] <= intent["deadline_at"]
                        and assignment["limit"] <= intent["max_cost_microusd"]
                    )
                else:
                    _check_limits(
                        policy,
                        intent["deadline_at"] - self.clock(),
                        intent["max_cost_microusd"],
                        count,
                    )
                if count is not None:
                    expiry = read_object(directory / "state.json")["plan"].get(
                        "prepared_offer_expires_at"
                    )
                    if (
                        expiry
                        and datetime.fromisoformat(expiry).timestamp() <= self.clock()
                    ):
                        raise controller.NotSubmitted("campaign_gemma_offer_expired")
                worker._pin(output / "assignment.json", assignment)
                env.create(plan.plan_id)
        return self.reconcile(intent, directory)

    def reconcile(self, intent, directory):
        output = _output(directory, intent)
        if not (output / "assignment.json").exists():
            raise controller.NotSubmitted("campaign_gemma_vast_not_submitted")
        assignment = _saved(output, intent)
        plan_id = assignment["binding"]["plan_id"]
        _require(self.rental._plan(plan_id).checksum == assignment["lease_sha256"])
        record = self.rental.journal.record(plan_id)
        if record.state in {"planned", "failed"} and record.instance_id is None:
            raise controller.NotSubmitted("campaign_gemma_vast_not_created")
        if record.instance_id is None:
            with self.rental._service() as env:
                record = env.reconcile(plan_id)
        if record.instance_id is None:
            return None
        worker._pin(output / "instance.json", {"instance_id": record.instance_id})
        return {
            "operation_id": intent["operation_id"],
            "resource_id": f"vm-{record.instance_id}",
            "cost_microusd": assignment["limit"],
        }

    def _prepare(self, directory, intent, output, assignment, supervisor):
        state = read_object(directory / "state.json")
        controller.check(directory, state)
        policy = state["plan"]["vast"]
        cfg = _config(directory, intent["name"], policy)
        return self._qualify(output, assignment, cfg, supervisor=supervisor)

    def _qualify(self, output, assignment, cfg, *, probe_id=None, supervisor=None):
        binding = assignment["binding"]
        instance = read_object(output / "instance.json")
        _require(assignment["deadline_unix"] > self.clock() + _CLEANUP_RESERVE_SECONDS)
        with self.rental._service() as env:
            record = env.reconcile(binding["plan_id"])
        _require(record.instance_id == instance["instance_id"])
        if record.state != "running":
            _require(record.state not in {"failed", "destroyed", "exited", "stopped"})
            return None
        self.rental.authorize_prepared_cleanup(
            **binding,
            plan_sha256=assignment["lease_sha256"],
            commit=assignment["commit"],
            **instance,
        )

        def prepare():
            guard = (
                self.guard
                if probe_id is not None
                else self._guard_for(output.parents[1])
            )
            if probe_id is None and self.guard is _guard:
                _check_stage(
                    guard.stage,
                    read_object(output.parents[1] / "state.json")["plan"]["vast"],
                )
            return guard("prepare", {**assignment, **instance})

        def reconcile_host(_code):
            with self.rental._service() as env:
                fresh = env.reconcile(binding["plan_id"])
            _require(
                fresh.instance_id == instance["instance_id"]
                and fresh.state == "running"
            )

        prepared = (
            supervisor.run("bootstrap", prepare, repair=reconcile_host)
            if supervisor
            else prepare()
        )
        cfg.update(
            **binding,
            plan_sha256=assignment["lease_sha256"],
            prepared_host={**prepared["host"], **instance},
        )
        worker._pin(output / "config.json", cfg)

        def qualify():
            return lease.qualify(self.rental, cfg, binding)

        if supervisor:

            def reconnect(_code):
                reconcile_host(_code)
                lease.check_prepared(self.rental, cfg)

            supervisor.run("qualify", qualify, repair=reconnect)
        else:
            qualify()
        seconds = int(assignment["deadline_unix"] - self.clock())
        quote = worker._quote(self.rental, cfg, binding, seconds)
        _require(
            quote["instance_id"] == record.instance_id
            and quote["estimated_microusd"] <= assignment["limit"]
            and (
                probe_id is not None
                or Path(cfg["bundle"]).stat().st_size <= quote["max_upload_bytes"]
            )
        )
        owner = {
            "binding": binding,
            "job_sha256": worker.panel.fingerprint(cfg),
            "deadline_unix": assignment["deadline_unix"],
            "quote": quote,
            "run_id": probe_id or worker.validate(cfg, require_review=False)["run_id"],
            "collection_reserve_seconds": cfg["collection_reserve_seconds"],
            "plan_sha256": assignment["lease_sha256"],
        }
        worker._pin(output / "ownership.json", owner)
        return cfg, owner

    def _execute(self, directory, intent, output):
        assignment = _saved(output, intent)
        state = read_object(directory / "state.json")
        controller.check(directory, state)
        policy = state["plan"]["vast"]
        _require(intent["name"] == "control" and self.approved(intent))
        supervisor = Supervisor(
            directory,
            assignment["deadline_unix"] - _CLEANUP_RESERVE_SECONDS,
            self.clock,
            wait_seconds=policy.get("intervention_seconds", 60),
            measured_start=(
                lambda stage: measured_start(
                    directory,
                    stage,
                    state["plan"]["performance_basis"],
                    assignment["deadline_unix"],
                )
            )
            if "performance_basis" in state["plan"]
            else None,
            latest_start=_latest_starts(
                directory, output, state["plan"], assignment["deadline_unix"]
            ),
        )
        if (output / "ownership.json").exists():
            cfg = read_object(output / "config.json")
            owner = read_object(output / "ownership.json")
            _require(
                owner["job_sha256"] == worker.panel.fingerprint(cfg)
                and owner["plan_sha256"] == assignment["lease_sha256"]
                and owner["binding"] == assignment["binding"]
                and owner["deadline_unix"] == assignment["deadline_unix"]
                and owner["quote"]["instance_id"]
                == read_object(output / "instance.json")["instance_id"]
            )
        else:
            _require(not (directory / "stop.json").exists())
            ready = self._prepare(directory, intent, output, assignment, supervisor)
            if ready is None:
                return
            cfg, owner = ready
        if "probe_sha256" in policy:
            root = controller.inputs(directory) / "nf4"
            digest = policy["probe_sha256"]
            _, request = baseline.prepare(root, digest)
            probe_owner = {**owner, "run_id": request["run_id"]}
            result = supervisor.run(
                "nf4",
                lambda: baseline.measure(
                    self.rental, cfg, probe_owner, root, digest, run_root=directory
                ),
                repair=lambda _: lease.check_prepared(self.rental, cfg),
            )
            _require(
                result.get("target") == state["plan"]["competence"]["target"]
                and result["gap_confirmed"]
                == baseline.probe_confirms(result, result["target"]),
                "campaign_gemma_probe_target_mismatch",
            )
            worker._pin(output / "probe.json", result)
            if not result["gap_confirmed"]:
                worker._pin(output / "finished.json", {"arms": []})
                return
        candidate = _config(directory, "candidate", policy)
        _require(
            sum(Path(c["bundle"]).stat().st_size for c in (cfg, candidate))
            <= owner["quote"]["max_upload_bytes"]
        )
        for arm in controller.ARMS:
            _require(
                self.approved(intent) and not (output / "release-intent.json").exists()
            )
            if arm == "candidate":
                candidate.update(
                    **owner["binding"],
                    plan_sha256=owner["plan_sha256"],
                    prepared_host=cfg["prepared_host"],
                )
                cfg = candidate
                owner = {
                    **owner,
                    "job_sha256": worker.panel.fingerprint(cfg),
                    "run_id": worker.validate(cfg, require_review=False)["run_id"],
                }
                target = output.parent / arm
                target.mkdir(exist_ok=True, mode=0o700)
                worker._pin(target / "config.json", cfg)
                worker._pin(target / "ownership.json", owner)
            else:
                target = output
            if not (target / "dev-collected.json").exists():
                worker._collect_owned(
                    self.rental,
                    cfg,
                    owner,
                    target,
                    stop_path=directory / "stop.json",
                    supervisor=supervisor,
                )
            self._verify_arm(target, arm, directory, {})
            for name in ("base", "control") if arm == "control" else ("candidate",):
                controller._generation(directory, state, name)
        worker._pin(output / "finished.json", {"arms": list(controller.ARMS)})

    def _background(self, directory, intent, output):
        try:
            with file_lock(output / "collect.lock", blocking=False):
                if any(
                    (output / f).exists()
                    for f in (
                        "failed.json",
                        "finished.json",
                        "release-intent.json",
                    )
                ):
                    return
                try:
                    self._execute(directory, intent, output)
                except Exception as exc:
                    # No remote output, tokens or SSH arguments in the error marker.
                    atomic_json(output / "failed.json", {"error": type(exc).__name__})
        except BlockingIOError:
            return

    def _launch(self, directory, intent, output):
        threading.Thread(
            target=self._background, args=(directory, intent, output), daemon=True
        ).start()

    def collect(self, intent, receipt, directory):
        output = _output(directory, intent)
        if (output / "failed.json").exists():
            if (directory / "window-stop.json").exists():
                raise ValueError("campaign_gemma_window_exhausted")
            raise ValueError("campaign_gemma_vast_worker_failed")
        if not (output / "finished.json").exists():
            self._launch(directory, intent, output)
            return False
        state = read_object(directory / "state.json")
        controller.check(directory, state)
        arms = read_object(output / "finished.json")["arms"]
        if "probe_sha256" in state["plan"]["vast"]:
            receipt["probe"] = read_object(output / "probe.json")
            _require(
                receipt["probe"] == read_object(directory / "measurement/result.json")
                and receipt["probe"]["manifest_sha256"]
                == state["plan"]["vast"]["probe_sha256"]
            )
            if receipt["probe"]["gap_confirmed"] is False:
                _require(arms == [])
                return True
        _require(arms == list(controller.ARMS))
        receipt["runs"] = {}
        for arm in controller.ARMS:
            info = {}
            self._verify_arm(output.parent / arm, arm, directory, info)
            receipt["runs"][arm] = info
        return True

    @staticmethod
    def _verify_arm(output, arm, directory, receipt):
        _require(
            all(
                (output / name).is_file()
                for name in (
                    "train-verified.json",
                    "candidate/identity.json",
                    "train.zip",
                    "generations.json",
                    "ownership.json",
                )
            ),
            "campaign_gemma_evidence_missing",
        )
        evidence = read_object(output / "dev-collected.json")
        verified = read_object(output / "train-verified.json")
        identity = read_object(output / "candidate/identity.json")
        _require(
            evidence["archive"]
            == file_fingerprint(output / "train.zip")
            == verified["archive"]
            == identity["archive"]
            and verified["receipt"] == identity["adapter"]
            and evidence["generations"] == file_fingerprint(output / "generations.json")
            and evidence["run_id"] == read_object(output / "ownership.json")["run_id"]
        )
        copies = [("candidate", arm)]
        if arm == "control":
            copies.append(("base", "base"))
        for src, dst in copies:
            folder = directory / dst
            folder.mkdir(mode=0o700, exist_ok=True)
            for path in (output / src).glob("*.json"):
                worker._pin(folder / path.name, read_object(path))
        receipt["archive_sha256"] = evidence["archive"]
        receipt["run_id"] = evidence["run_id"]
        return True

    def release(self, intent, receipt, directory):
        output = _output(directory, intent)
        assignment = _saved(output, intent)
        binding = assignment["binding"]
        instance = read_object(output / "instance.json")
        instance_id = instance["instance_id"]
        plan = self.rental._plan(binding["plan_id"])
        _require(
            plan.checksum == assignment["lease_sha256"]
            and plan.finish_policy == "destroy"
            and receipt["resource_id"] == f"vm-{instance_id}"
        )
        worker.seal_release(output, binding)
        pin = self.rental._release_pin(plan, binding["campaign_id"])
        if pin is None:
            # A VM may never reach running. Only the pre-armed independent
            # controller can close it without a local qualified release pin.
            (self.guard if intent["name"] == "probe" else self._guard_for(directory))(
                "close", {**assignment, **instance}
            )
            with self.rental._service() as env:
                _require(
                    self.rental._observe_closed(env, plan, instance_id),
                    "campaign_gemma_cleanup_pending",
                )
            atomic_json(output / "cleanup.json", {"state": "destroyed", **instance})
            return {"billing_status": "unavailable", "billed_microusd": None}
        _require(
            pin["instance_id"] == instance_id and pin["commit"] == assignment["commit"]
        )
        if not worker._closed(output):
            result = self.rental.cleanup(**binding)
            atomic_json(output / "cleanup.json", result)
        else:
            result = read_object(output / "cleanup.json")
        _require(
            result["state"] == "destroyed" and result["instance_id"] == instance_id,
            "campaign_gemma_cleanup_pending",
        )
        worker._refresh_cost(self.rental, binding, output)
        return read_object(output / "billing.json")

    def refresh_charges(self, intent, directory):
        output = _output(directory, intent)
        if not (output / "billing.json").is_file():
            return None
        assignment = _saved(output, intent)
        with file_lock(output / "release.lock"):
            worker._refresh_cost(self.rental, assignment["binding"], output)
            return read_object(output / "billing.json")
