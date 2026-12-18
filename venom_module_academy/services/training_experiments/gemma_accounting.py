"""Account for one confirmed VM lifetime. Timings never authorize payment."""

import json
import math
from statistics import median
from zipfile import BadZipFile, ZipFile

from venom_module_academy.training.scripts.academy import (
    gemma_conversation_compare as panel,
)
from .retention import read_object, file_fingerprint

_INVALID = (
    KeyError,
    TypeError,
    ValueError,
    OSError,
    AttributeError,
    OverflowError,
    BadZipFile,
    RecursionError,
)
_MODEL = ("nf4", "control.train", "control.dev", "candidate.train", "candidate.dev")


def _number(value):
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        raise ValueError("invalid_measurement")
    return value


def _model_time(root, stage):
    folder = (
        root / "measurement" if stage == "nf4" else root / "vast" / stage.split(".")[0]
    )
    if stage.endswith(".train"):
        proof = read_object(folder / "train-verified.json")
        archive = folder / "train.zip"
        if (
            proof["archive"] != file_fingerprint(archive)
            or proof["result"]["complete"] is not True
        ):
            raise ValueError("unverified_training")
        with ZipFile(archive) as bundle:
            segments = json.loads(bundle.read("payload/metrics.json"))[
                "training_segments_seconds"
            ]
            if not isinstance(segments, list) or not all(
                _number(v) > 0 for v in segments
            ):
                raise ValueError("invalid_segments")
            return sum(segments)
    reply = read_object(folder / "generation-reply.json")
    intent = read_object(folder / "generation-intent.json")
    if (
        reply["complete"] is not True
        or reply["request_sha256"] != intent["request_sha256"]
        or reply["sha256"] != panel.fingerprint(reply["data"])
    ):
        raise ValueError("unverified_generation")
    return _number(reply["data"]["generation_seconds"])


def _intervals(root, start, end, issues):
    last = {}
    spans = []
    for path in sorted((root / "supervision").glob("*.json")):
        if path.name.startswith("repair-"):
            continue
        event = read_object(path)
        key = event["invocation"]
        at = _number(event["at"])
        if not start <= at <= end:
            issues.add("outside_lease")
            continue
        previous = last.pop(key, None)
        if previous:
            since, stage, kind = previous
            if at < since or event["stage"] != stage:
                issues.add("invalid_sequence")
            else:
                spans.append((since, at, stage if kind == "running" else kind))
        elif event["state"] in ("completed", "failed"):
            issues.add("missing_start")
        if event["state"] not in ("completed", "failed"):
            last[key] = (at, event["stage"], event["state"])
    if last:
        issues.add("missing_end")
    cursor = start
    totals = {}
    for left, right, name in sorted(spans):
        if left < cursor:
            issues.add("overlap")
        totals[name] = totals.get(name, 0) + max(0, right - max(cursor, left))
        cursor = max(cursor, right)
    totals["unattributed"] = max(0, end - start - sum(totals.values()))
    return totals


def summarize(root, plan, charges, *, probe_only=False):
    issues = set()
    result = {
        "eligible_for_history": False,
        "billing_status": charges.get("billing_status"),
        "billed_microusd": charges.get("billed_microusd"),
        "estimated_microusd": charges.get("estimated_microusd"),
    }
    try:
        start, end = _number(charges["lease_start"]), _number(charges["lease_end"])
        seconds = end - start
        if seconds <= 0:
            raise ValueError("invalid_lease")
        assignment = read_object(root / "vast/control/assignment.json")
        totals = _intervals(root, start, end, issues)
        result.update(
            host_id=assignment["host_id"],
            machine_id=assignment["machine_id"],
            lease_seconds=seconds,
            stage_seconds=totals,
        )
        billed = charges.get("billed_microusd")
        if (
            charges["billing_status"] == "provisional"
            and type(billed) is int
            and billed >= 0
        ):
            # Cumulative rounding preserves the exact provider total including fees.
            allocated = elapsed = 0
            costs = {}
            for name, duration in totals.items():
                elapsed += duration
                target = round(billed * elapsed / seconds)
                costs[name] = target - allocated
                allocated = target
            result["allocated_microusd"] = costs
        else:
            issues.add("billing_incomplete")
        measured = {}
        result["scope"] = "nf4_only" if probe_only else "campaign"
        for stage in ("nf4",) if probe_only else _MODEL:
            if stage == "nf4" and "probe_sha256" not in plan["vast"]:
                continue
            try:
                duration = _model_time(root, stage)
                if not 0 < duration <= totals[stage]:
                    raise ValueError("invalid_duration")
                measured[stage] = duration
            except _INVALID:
                issues.add("missing_or_invalid:" + stage)
        result["measured_seconds"] = measured
        if not issues - {"billing_incomplete"}:
            work = sum(measured.values())
            result.update(
                model_seconds=work,
                model_share=work / seconds,
                majority=work * 2 > seconds,
            )
            result["overhead_seconds"] = seconds - work
            if not issues:
                result["model_allocated_microusd"] = round(billed * work / seconds)
                result["overhead_allocated_microusd"] = (
                    billed - result["model_allocated_microusd"]
                )
            if not probe_only and (forecast := plan.get("lease_forecast")):
                result["delta_seconds"] = seconds - forecast["seconds"]
                result["delta_model_seconds"] = work - forecast["model_seconds"]
                if not issues:
                    result["delta_microusd"] = billed - forecast["microusd"]
        result["eligible_for_history"] = not probe_only and not issues
    except _INVALID:
        issues.add("missing_or_invalid_lease_evidence")
    result["issues"] = sorted(issues)
    return result


def _scope(plan):
    return (
        plan["pair_sha256"],
        plan["code_sha256"],
        plan["generation_profile_sha256"],
        plan["vast"].get("probe_sha256"),
    )


def history(root, *, plan=None):
    """Only sealed, completed sibling campaigns for the same workload."""
    samples = {}
    scope = _scope(
        plan if plan is not None else read_object(root / "state.json")["plan"]
    )
    for sibling in root.parent.iterdir() if root.parent.exists() else ():
        if sibling == root or sibling.is_symlink() or not sibling.is_dir():
            continue
        try:
            state = read_object(sibling / "state.json")
            path = sibling / "report.json"
            if state["status"] != "completed" or state[
                "report_sha256"
            ] != file_fingerprint(path):
                continue
            report = read_object(path)
            row = report["lease_accounting"]
            if (
                _scope(report["plan"]) != scope
                or row["eligible_for_history"] is not True
            ):
                continue
            share = _number(row["model_share"])
            if not 0 < share <= 1:
                continue
            key = row["host_id"], row["machine_id"]
            forecast = report["plan"].get("lease_forecast")
            factor = 1
            if forecast:
                factor = max(
                    _number(row["lease_seconds"])
                    / max(1, _number(forecast["seconds"])),
                    _number(row["billed_microusd"])
                    / max(1, _number(forecast["microusd"])),
                )
            samples.setdefault(key, []).append((share, factor))
        except _INVALID:
            continue
    return {
        key: dict(
            samples=len(values),
            model_share=median(v[0] for v in values),
            penalty=max(
                1, 0.5 / median(v[0] for v in values), median(v[1] for v in values)
            ),
        )
        for key, values in samples.items()
    }
