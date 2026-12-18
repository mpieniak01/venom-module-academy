"""Durable DEV96 preparation. Only an explicit, revision-bound grant can dispatch reviews."""

import argparse
import json
import re
import shutil
import time
from copy import deepcopy
from math import ceil
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from pydantic import TypeAdapter
from venom_core.core.environment_policy import ensure_data_mutation_allowed
from ..remote_training.lifecycle import atomic_json, file_lock
from ..remote_training.paths import operator_path
from ...training.scripts.academy import gemma_execution_plan as economics
from . import gemma_process_qualification as proc, remote_gemma as controller
from .campaign_schema import CampaignId
from .retention import file_fingerprint as sha

r = proc.r
read = proc.read
PACKET = ("intent.json", "key.json", "reviewer.json", "reference.json", "panel.json")
INPUTS = (
    "dev.json",
    "rubric.md",
    "pair.json",
    "request.json",
    "preflight.json",
    "weights.json",
    "control/input.zip",
    "candidate/input.zip",
    "nf4/dev.json",
    "nf4/weights.json",
    "nf4/campaign.json",
    "nf4/vast-profile.json",
)
ERRORS = (ValueError, TypeError, KeyError, OSError, AttributeError, IndexError)


def reason(exc):
    if isinstance(exc, FileNotFoundError):
        return "missing_" + Path(exc.filename).name
    return str(exc) if re.fullmatch("[a-z_0-9]+", str(exc)) else type(exc).__name__


def _discover(root):
    # Both the native index and the legacy migration bind panels by content.
    manifest = root / "preparation.json"
    if manifest.exists():
        spec = read(operator_path(manifest))
        panels = [
            operator_path(root / "panels" / TypeAdapter(CampaignId).validate_python(x))
            for x in spec["panels"]
        ]
        return panels, root / "qualification", spec
    files = list(root.glob("qualification-live-*/qualification-result.json"))
    if len(files) != 1:
        raise ValueError("qualification_manifest_missing")
    path = operator_path(files[0])
    spec = read(path)
    proof = spec["process"]
    if proof["campaign_sha256"] != sha(root / "campaign.json") or proof[
        "rubric_sha256"
    ] != sha(root / "rubric.md"):
        raise ValueError("archive_identity_changed")
    wanted = [v["panel_sha256"] for v in proof["panels"] if v["current"]]
    found = {}
    for file in sorted(root.parent.glob("*/generalization-*/[AB]/panel.json")):
        _, digest = proc.review.compare.read_panel(operator_path(file))
        if digest in wanted:
            found[digest] = file.parent
    if set(found) != set(wanted):
        raise ValueError("archive_panels_missing")
    return [found[x] for x in wanted], path.parent, spec


def _recover_charges(home):
    # The per-key ledger is committed before the campaign cache. Reconcile
    # a crash in between without looking up a credential or opening a client.
    for marker in (home / "jobs").glob("*/*.ledger"):
        token = marker.stem
        if not re.fullmatch("[0-9a-f]{64}", token):
            raise ValueError("receipt_key")
        batch = operator_path(marker.parent)
        payer = r.digest(str(batch))
        cache = r.ReviewCache(home / "supplement")
        with file_lock(cache.root / "review-cache.lock"):
            cached, owner = cache.read(token)
            if cached and cached.get("state") == "received":
                continue
            saved = r._saved_reservation(batch, token, payer, legacy_pending=False)
            if (
                saved is None
                and cached is None
                and read(marker).get("phase") == "preparing"
            ):
                continue
            if saved is None or owner not in (None, payer):
                raise ValueError("orphan_reservation")
            if saved != cached:
                cache.write(token, payer, saved)


def ledger(folder, spec, home):
    _recover_charges(home)
    rows = {}
    ids = set()
    spent = reserved = Decimal(0)
    for cache_path in [folder / "cache", home / "supplement"]:
        if not cache_path.exists():
            continue
        cache = r.ReviewCache(cache_path)
        with file_lock(cache.root / "review-cache.lock"):
            for (_, key), row in cache.snapshot().items():
                if not re.fullmatch("[0-9a-f]{64}", key):
                    raise ValueError("receipt_key")
                if key in rows and row == rows[key]:
                    continue
                if key in rows or row.get("id") in ids:
                    raise ValueError("receipt_conflict")
                rows[key] = row
                if row["state"] == "pending":
                    reserved += r._money(row["reserved"])
                elif row["state"] == "received" and row.get("id"):
                    ids.add(row["id"])
                    spent += r._money(row["cost"])
                else:
                    raise ValueError("receipt_unknown")
        if (
            cache_path.name == "cache"
            and spec.get("receipts_digest")
            and r.digest(rows) != spec["receipts_digest"]
        ):
            raise ValueError("receipts_changed")
    if spec.get("receipts_digest") and not (folder / "cache").is_dir():
        raise ValueError("receipts_missing")
    if spec.get("unique_receipts", 0) > len(rows):
        raise ValueError("receipts_missing")
    return rows, dict(
        receipts=len(rows),
        spent_usd=str(spent),
        reserved_usd=str(reserved),
        pending=sum(v["state"] == "pending" for v in rows.values()),
        limit_usd=str(r._money(spec["limit_usd"])),
    )


def _missing(single, profile, rubric, receipts):
    trace = {}
    if proc._receive(single, rubric, profile, receipts, trace) is not None:
        return None
    original = r.request(single, rubric, profile=profile)
    key = r.digest(original)
    row = r._read_optional(receipts / (key + ".json"))
    if profile == r.PRIMARY:
        if row is None:
            return single, None
        try:
            r._checked_grade(single, row, r.reserve(original), profile=profile)
        except r.IncompleteReview:
            return r.exact_turns(single), key
        except ERRORS:
            pass
    elif row is None:
        for extended in (False, True):
            case = r.exact_turns(single, extended_mini=extended)
            payload = r.request(case, rubric, profile=profile)
            key = r.digest(payload)
            row = r._read_optional(receipts / (key + ".json"))
            if row:
                if repair := proc.mini_repair(single, row, payload):
                    return repair, key
                break
        if row is None:
            return case, None
    raise ValueError("manual_receipt_reconciliation")


def jobs(archives, report):
    primary = any(x["primary_missing_jobs"] for x in report["panels"])
    profile = r.PRIMARY if primary else r.ARCHIVE_MINI
    queue = {}
    for folder, path, first, second in archives:
        packet = read(folder / "reviewer.json")
        rubric = path.read_text()
        if not primary:
            panel, digest = proc.review.compare.read_panel(folder / "panel.json")
            _, _, packet, _ = proc._route(packet, panel, digest, rubric, first, {})
        for case in r.review_cases(packet["cases"], rubric):
            missing = _missing(case, profile, rubric, first if primary else second)
            if not missing:
                continue
            single, old = missing
            payload = r.request(single, rubric, profile=profile)
            token = r.digest(payload)
            if (first / (token + ".json")).exists():
                raise ValueError("repair_exhausted")
            queue[token] = (
                single,
                dict(
                    request=token,
                    replaces=old,
                    case=case["id"],
                    turns=case.get("review_turns", [1, 2, 3]),
                    model=profile.model,
                    cap_usd=str(r.reserve(payload)),
                ),
            )
    return profile, queue


def _check_code(root, policy, source):
    from . import gemma_vast_executor as vast
    from ..remote_training.host import code_identity
    from ..layout import CORE_ROOT

    stage = vast._check_stage(root / "staging", policy)
    weights = read(root / "weights.json")
    transfer = vast._transfer_budget(
        weights,
        sum((root / f"{arm}.zip").stat().st_size for arm in controller.ARMS),
        stage,
        vast.WorkloadProfile.model_validate(policy["profile"]),
    )
    commit = policy["commit"]
    if (
        not re.fullmatch("[0-9a-f]{40}", commit)
        or (root / "staging/academy.commit").read_text().strip() != commit
    ):
        raise ValueError("worker_commit")
    vast.lease._check_code(commit)
    _, panel = proc.review.compare.read_panel(root / "dev.json")
    config = {k: policy[k] for k in ("context", "system", "seed", "max_new_tokens")}
    config.update(
        weights=weights,
        panel=panel,
        do_sample=False,
        worker=vast.lease.pinned_source_checksum(
            commit, "venom_core/services/gemma4_operator/training_worker.py"
        ),
        evaluator=vast.lease.pinned_source_checksum(
            commit, "scripts/academy/gemma_vast_generate.py"
        ),
    )
    if proc.review.compare.fingerprint(config) != source["generation_profile_sha256"]:
        raise ValueError("generation_changed")
    directory = root.parents[1] / "offline" / "campaigns" / root.name
    for arm in controller.ARMS:
        ident = vast.worker.validate(
            vast._config(directory, arm, policy), require_review=False
        )["identity"]
        if ident["code_sha256"] != source["code_sha256"] or ident[
            "code_sha256"
        ] != code_identity(CORE_ROOT, model=ident["model"]):
            raise ValueError("worker_changed")
    return transfer


def forecast(root, source):
    policy = source["vast"]
    spec = controller.GemmaSpec.model_validate(read(root / "request.json"))
    plan = dict(
        request=spec.model_dump(),
        vast=policy,
        lease_scope="campaign_v1",
        competence=read(root / "pair.json")["competence"],
    )
    controller.reviews.allocate_budget(plan, source)
    cases, _ = proc.review.compare.read_panel(root / "dev.json")
    plan["reference_message_microusd"] = controller.reviews.reference_message_budget(
        cases, (root / "rubric.md").read_text()
    )
    limits = controller.reviews.provider_limits(plan)
    estimate = economics.plan_pilot(root, policy["execution_estimates"])
    option = economics.campaign_option(root, plan["vast"])
    total = option["lease_reservation_microusd"] + sum(
        plan["review_pool"]["reserves"].values()
    )
    wall = policy["seconds"] + 2 * policy["review_seconds"]
    if total > spec.max_cost_microusd or wall > spec.max_seconds:
        raise ValueError("campaign_limits_exceeded")
    return dict(
        target=estimate["target"] or estimate["scenario_target"],
        options=estimate["options"],
        total_microusd=total,
        seconds=wall,
        review_pool=plan["review_pool"],
        provider_limits=limits,
    )


def _copy(path, target):
    operator_path(path)
    operator_path(target)
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    shutil.copyfile(path, target)
    target.chmod(path.stat().st_mode & 0o700)


def _package(root, work, source, panels, rows):
    receipts = work / "receipts"
    receipts.mkdir(mode=0o700, parents=True, exist_ok=True)
    for key, row in rows.items():
        atomic_json(receipts / (key + ".json"), row)
    if {p.stem for p in receipts.glob("*.json")} != set(rows):
        raise ValueError("unexpected_receipt")
    archives = []
    for i, folder in enumerate(panels):
        target = work / "panels" / str(i)
        for name in PACKET:
            _copy(folder / name, target / name)
        archives.append((target, work / "rubric.md", receipts, receipts))
    source.update(
        automatic_start=False,
        independent_review_ready=False,
        process_archives=[[str(x.relative_to(work)) for x in row] for row in archives],
    )
    atomic_json(work / "campaign.json", source)
    for name in ("rubric.md", "dev.json", "nf4/dev.json"):
        _copy(root / name, work / name)
    return archives


def seal(root, work, source):
    from .gemma_vast_local import STAGING_FILES

    for name in (
        *INPUTS,
        "control.zip",
        "candidate.zip",
        *("staging/" + x for x in (*STAGING_FILES, "SHA256SUMS")),
    ):
        _copy(root / name, work / name)
    spec = read(work / "request.json")
    spec["campaign_id"] = work.name
    atomic_json(work / "request.json", spec)
    source.update(
        id=work.name, independent_review_ready=True, manual_plan_approval=True
    )
    atomic_json(work / "campaign.json", source)
    pins = controller._pins(work, source)
    proc.verify_campaign(
        work,
        pins["process_sha256"],
        pins,
        dict(
            independent_review=dict(
                reviewer_id=proc.review.qualification.reviewer_sha256(r.ARCHIVE_MINI)
            )
        ),
    )
    return pins["process_sha256"]


def _select_market(root, policy, rows, credit, history, source_hash):
    from ...training.scripts.academy import vast_quote as q

    original = economics.plan_pilot(root, policy["execution_estimates"])
    base = original["options"]["vast"]
    weights = original["workload"]["weights_bytes"]
    reference = Decimal(str(policy["profile"]["min_download_mbps"]))
    megabits = Decimal(weights) * 8 / 1000000
    ceiling = min(credit * 1000000, policy["max_cost_microusd"])
    candidates = []
    for row in rows:
        quote = row.quote
        hourly = ceil(quote.hourly_usd * 1000000)
        if (
            hourly <= 0
            or hourly > policy["max_hourly_microusd"]
            or quote.transfer_usd is None
            or quote.transfer_usd < 0
            or quote.total_usd
            > quote.transfer_usd
            + quote.hourly_usd * Decimal(policy["profile"]["duration_minutes"]) / 60
            + Decimal("0.000001")
        ):
            continue
        transfer = ceil(quote.transfer_usd * 1000000)
        minutes = min(policy["seconds"] // 60, int((ceiling - transfer) * 60 // hourly))
        # Recover time only from a faster download, never from training or data collection.
        download = base["stages"]["download_weights"]["seconds"] - (
            policy["seconds"] - minutes * 60
        )
        if download <= 0 or minutes <= 0:
            continue
        minimum = max(ceil(reference), ceil(megabits / download))
        if (q.amount(row.offer.get("inet_down")) or 0) < minimum:
            continue
        price, _ = q._transfer_estimate(row, reference, megabits)
        sample = history.get(
            (row.offer.get("host_id"), row.offer.get("machine_id")), {}
        )
        candidates.append(
            (
                price * Decimal(str(sample.get("penalty", 1))),
                row.offer["id"],
                minutes,
                minimum,
                hourly,
                transfer,
                row,
            )
        )
    if not candidates:
        raise ValueError("no_vast_offer_within_budget")
    _, identifier, minutes, minimum, hourly, transfer, row = min(
        candidates, key=lambda x: x[:2]
    )
    proposal = deepcopy(policy)
    proposal["profile"].update(duration_minutes=minutes, min_download_mbps=minimum)
    estimates = proposal["execution_estimates"]
    proposal["seconds"] = estimates["max_vast_seconds"] = minutes * 60
    stamp = row.quote.observed_at
    estimates["vast"].update(
        hourly_microusd=hourly,
        transfer_microusd=transfer,
        download_mbps=minimum,
        qualified=False,
        evidence=f"Vast {identifier} {stamp.isoformat()}. Timings simulated.",
    )
    option = economics.campaign_option(root, proposal)
    if option["lease_margin_seconds"] < max(0, base["lease_margin_seconds"]):
        raise ValueError("lease_margin_reduced")
    if sha(root / "campaign.json") != source_hash:
        raise ValueError("offer_source_changed")
    return dict(
        campaign_sha256=source_hash,
        proposed_vast=proposal,
        expires_at=(stamp + timedelta(minutes=10)).isoformat(),
        market=dict(
            offer=identifier,
            observed_at=stamp.isoformat(),
            eligible=len(rows),
            within_budget=len(candidates),
            advertised_mbps=float(row.offer["inet_down"]),
            minimum_mbps=minimum,
            minutes=minutes,
            hourly_microusd=hourly,
            transfer_microusd=transfer,
            lease_microusd=option["lease_reservation_microusd"],
        ),
    )


def _refresh(root, directory, source):
    from ...training.scripts.academy import vast_quote as q

    source_hash = sha(root / "campaign.json")
    if read(root / "campaign.json") != source:
        raise ValueError("offer_source_changed")
    _snapshot(root, source)
    policy = deepcopy(source["vast"])
    policy["max_cost_microusd"] = forecast(root, source)["review_pool"][
        "lease_microusd"
    ]
    profile = q._academy_profile(q.WorkloadProfile.model_validate(policy["profile"]))
    history = controller.gemma_accounting.history(
        directory, plan=dict(source, pair_sha256=sha(root / "pair.json"))
    )
    with q.VastTextRental.from_settings()._service() as env:
        q.verify_template(env.client, profile)
        credit = q.amount(env.client.account().get("credit"))
        if credit is None:
            raise ValueError("vast_credit_unavailable")
        rows = q.eligible_offers(env.search(profile), profile)
    return _select_market(root, policy, rows, credit, history, source_hash)


def _snapshot(root, source, cached=None):
    draft = operator_path(cached if cached and cached.exists() else root / "offer.json")
    if draft.exists():
        proposal = read(draft)
        if proposal["campaign_sha256"] != sha(root / "campaign.json"):
            raise ValueError("offer_source_changed")
        source["vast"] = proposal["proposed_vast"]
        source["offer_expires_at"] = proposal["expires_at"]
    else:
        drafts = sorted(root.glob("prelaunch-*.json"))
        if drafts:
            draft = operator_path(drafts[-1])
    if draft.name != "offer.json" and draft.exists():
        proposal = read(draft)
        if proposal["campaign_sha256"] != sha(root / "campaign.json"):
            raise ValueError("offer_source_changed")
        source["vast"] = proposal["proposed_vast"]
        return dict(as_of=proposal["market_snapshot"], current=False)
    expiry = source.get("offer_expires_at")
    return dict(
        market=proposal.get("market") if draft.exists() else None,
        expires=expiry,
        current=bool(
            expiry
            and datetime.fromisoformat(expiry).tzinfo
            and datetime.fromisoformat(expiry).timestamp() > time.time()
        ),
    )


def _revision(root, source, panels, rows, spec):
    paths = [root / name for name in (*INPUTS, "control.zip", "candidate.zip")]
    paths.extend(folder / name for folder in panels for name in PACKET)
    return r.digest(
        [
            source,
            spec,
            r.digest(rows),
            [sha(operator_path(x)) if x.is_file() else None for x in paths],
            [
                sha(Path(mod.__file__))
                for mod in (proc, proc.evidence, r, proc.review, controller, economics)
            ],
            sha(Path(__file__)),
        ]
    )


def _save(home, state, stage, action):
    state.update(stage=stage, next_action=action, updated=time.time())
    state["timeline"].append(
        dict(
            stage=stage,
            time=state["updated"],
            action=action,
            reasons=list(state["blockers"]),
            revision=state.get("revision"),
        )
    )
    atomic_json(home / "status.json", state)


def _step(home, state, stage):
    if (home / "pause.json").exists():
        _save(home, state, "paused", stage)
        raise Paused
    _save(home, state, stage, "continue")


class Paused(Exception):
    pass


def _evaluate(root, directory, home, state, grant):
    for filename in (*INPUTS, "control.zip", "candidate.zip", "staging"):
        operator_path(root / filename)
    source_hash = sha(operator_path(root / "campaign.json"))
    source = read(root / "campaign.json")
    if source["id"] != root.name or source.get("manual_plan_approval"):
        raise ValueError("campaign_identity")
    problems = state["blockers"]
    _step(home, state, "preflight")
    cache = operator_path(home / "offer.json")
    if state.pop("refresh_vast", False):
        try:
            proposal = _refresh(root, directory, deepcopy(source))
            atomic_json(cache, proposal)
        except (*ERRORS, r.httpx.HTTPError, RuntimeError) as exc:
            problems.append("market_" + reason(exc))
            cache = None
    for name, check in (
        ("offer", lambda: _snapshot(root, source, cache)),
        ("economics", lambda: forecast(root, source)),
        ("transfer", lambda: _check_code(root, source["vast"], source)),
    ):
        try:
            state[name] = check()
        except ERRORS as exc:
            problems.append(name + "_" + reason(exc))
    if sha(root / "campaign.json") != source_hash:
        raise ValueError("offer_source_changed")
    if not state.get("offer", {}).get("current"):
        problems.append("current_offer_needed")
    if info := state.get("economics"):
        limits = info["provider_limits"]
        if (
            state.get("offer", {}).get("market")
            and state["offer"]["current"]
            and limits["blockers"]
        ):
            # A quote is a proposal only. The executor checks both the configured
            # limits and live credit before provisioning, without mutating settings.
            state["start_requirements"] = limits
            state["start_blockers"] = ["provider_" + key for key in limits["blockers"]]
        else:
            problems.extend("provider_" + x for x in limits["blockers"])
        history = controller.gemma_accounting.history(
            directory, plan=dict(source, pair_sha256=sha(root / "pair.json"))
        )
        state["history_hosts"] = len(history)
    _step(home, state, "ledger")
    panels, folder, spec = _discover(root)
    rows, cost = ledger(folder, spec, home)
    state["qualification_cost"] = cost
    if cost["pending"]:
        problems.append("uncertain_charge")
    state["ledger_sha256"] = r.digest(rows)
    revision = _revision(root, source, panels, rows, spec)
    state["revision"] = revision
    name = "dev96-" + revision[:26]
    work = operator_path(home / name)
    work.mkdir(mode=0o700, exist_ok=True)
    _step(home, state, "qualification")
    checkpoint = home / (name + ".json")
    archives = _package(root, work, source, panels, rows)
    report_path = work / "qualification-report.json"
    saved = r._read_optional(checkpoint)
    if saved and report_path.is_file() and saved["sha256"] == sha(report_path):
        result = read(report_path)
        state["reused_qualification"] = True
    else:
        result = proc.qualify(work, archives, diagnostics=True)
        atomic_json(report_path, result)
        atomic_json(checkpoint, dict(sha256=sha(report_path)))
    state["evidence"] = name + "/qualification-report.json"
    state["panels"] = [
        dict(
            panel=p["panel_sha256"],
            **p["impact"],
            metrics=p["metrics"],
            reasons=dict(proc.Counter(x["reason"] for x in p["resolutions"])),
        )
        for p in result["panels"]
    ]
    if len(panels) != 2 or not all(p["current"] for p in result["panels"]):
        raise ValueError("two_current_panels_required")
    possible = all(p["impact"]["ceiling"] in (72, None) for p in result["panels"])
    if not possible:
        problems.append("threshold_unreachable")
    _step(home, state, "cost")
    if cost["pending"]:
        return "decision_required" if possible else "no_go"
    profile, queue = jobs(archives, result)
    details = [j for _, j in queue.values()]
    cap = sum((Decimal(j["cap_usd"]) for j in details), Decimal(0))
    remaining = (
        Decimal(cost["limit_usd"])
        - Decimal(cost["spent_usd"])
        - Decimal(cost["reserved_usd"])
    )
    cost.update(
        remaining_usd=str(remaining), supplement_cap_usd=str(cap), fits=cap <= remaining
    )
    state["missing"] = details
    if cap > remaining:
        problems.append("qualification_limit")
    if queue:
        problems.append(
            "primary_missing" if profile == r.PRIMARY else "secondary_missing"
        )
        if cap > r._money(r.runtime.SETTINGS.OPENROUTER_CONVERSATION_LIMIT_USD):
            problems.append("provider_conversation")
            return "no_go"
        if possible and cap <= remaining and not cost["pending"]:
            state["review_plan_sha256"] = r.digest([revision, details, str(cap)])
            if grant is not None:
                if grant != state["review_plan_sha256"]:
                    raise ValueError("review_authorization_changed")
                _step(home, state, "dispatch")

                def guard():
                    if (home / "pause.json").exists():
                        raise Paused

                batch = home / "jobs" / grant
                try:
                    r.run(
                        [dict(case, id=token) for token, (case, _) in queue.items()],
                        (work / "rubric.md").read_text(),
                        batch,
                        str(cap),
                        cache_root=home / "supplement",
                        profile=profile,
                        workers=min(4, len(queue)),
                        before_request=guard,
                    )
                except (ValueError, r.httpx.HTTPError):
                    # Always reconcile receipts even when one worker failed.
                    state["dispatch_interrupted"] = True
                _save(home, state, "reconcile", "replay")
                state["blockers"] = []
                state.pop("review_plan_sha256")
                return _evaluate(root, directory, home, state, None)
    elif (
        result["process_qualified"]
        and result["provider_receipts"]
        and not cost["pending"]
        and not problems
    ):
        _step(home, state, "package")
        target = operator_path(root.parent / name)
        if not target.exists():
            _check_code(root, source["vast"], source)
            pin = seal(root, work, source)
            work.rename(target)
        else:
            pin = controller._pins(target, read(target / "campaign.json"))[
                "process_sha256"
            ]
        state.update(
            package=name,
            process_sha256=pin,
            evidence=name + "/qualification-report.json",
        )
        if not problems:
            _step(home, state, "plan")
            prepared = controller.GemmaSpec.model_validate(
                read(target / "request.json")
            )
            plan = controller.plan(directory.parent / name, prepared)
            if plan["blockers"]:
                problems.extend(plan["blockers"])
            else:
                state["plan_sha256"] = controller.fingerprint(plan)
                from .remote_text import store_plan

                store_plan(directory.parent, name, plan, {})
                atomic_json(home / "plan.json", plan)
    elif not result["process_qualified"] or not result["provider_receipts"]:
        problems.append("qualification_incomplete")
    if not problems and state.get("plan_sha256"):
        if datetime.fromisoformat(state["offer"]["expires"]).timestamp() <= time.time():
            problems.append("current_offer_needed")
            return "no_go"
        return "ready_for_approval"
    if possible and "review_plan_sha256" in state:
        return "decision_required"
    return "no_go"


def prepare(directory, action="run", *, grant=None, refresh_vast=False):
    """The API always runs offline. CLI review authorization cannot start a lease."""
    TypeAdapter(CampaignId).validate_python(directory.name)
    root = controller.inputs(directory)
    home = operator_path(root.parent / ".preparation" / root.name)
    if action == "status":
        return read(operator_path(home / "status.json"))
    ensure_data_mutation_allowed("academy_campaign_remote_plan")
    if not root.is_dir():
        raise ValueError("campaign_missing")
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    pause = home / "pause.json"
    if action == "pause":
        atomic_json(pause, dict(requested=time.time()))
        return dict(status="pause_requested")
    if action not in ("run", "resume"):
        raise ValueError("unknown_action")
    with file_lock(home / "job.lock"):
        if action == "resume":
            pause.unlink(missing_ok=True)
        old = r._read_optional(home / "status.json") or {}
        state = dict(
            job=directory.name,
            offline=grant is None and not refresh_vast,
            refresh_vast=refresh_vast,
            automatic_start=False,
            timeline=old.get("timeline", [])[-50:],
            blockers=[],
            started=time.time(),
        )
        try:
            _step(home, state, "accepted")
            decision = _evaluate(root, directory, home, state, grant)
        except Paused:
            if state.get("stage") != "paused":
                state.pop("review_plan_sha256", None)
                _save(home, state, "paused", "reconcile")
            return state
        except ERRORS as exc:
            state.pop("review_plan_sha256", None)
            state["blockers"].append(reason(exc))
            decision = "no_go"
        state["decision"] = decision
        _save(home, state, "finished", decision)
        return state


def execute(campaign_id, action="run", *, grant=None, refresh_vast=False):
    from .operator import campaign_service

    directory = (
        campaign_service().experiments.root
        / "remote-text"
        / TypeAdapter(CampaignId).validate_python(campaign_id)
    )
    return prepare(directory, action, grant=grant, refresh_vast=refresh_vast)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("campaign_id")
    parser.add_argument(
        "--action", choices=("run", "resume", "pause", "status"), default="run"
    )
    parser.add_argument(
        "--approve-review-sha256", help="Authorize only the quoted review batch"
    )
    parser.add_argument(
        "--refresh-vast",
        action="store_true",
        help="Read current offers, without renting",
    )
    args = parser.parse_args()
    print(
        json.dumps(
            execute(
                args.campaign_id,
                args.action,
                grant=args.approve_review_sha256,
                refresh_vast=args.refresh_vast,
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
