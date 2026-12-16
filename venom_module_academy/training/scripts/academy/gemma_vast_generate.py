"""Generate matched DEV answers on the dedicated remote Gemma training host."""

import contextlib
import importlib.metadata
import json
import os
import sys
import time
from pathlib import Path

from venom_core.services.runtime_admission import RuntimeAdmission
from venom_module_academy.services.gemma4_operator.profile import MODEL, REVISION
from venom_module_academy.services.gemma4_operator.training import verified_checkpoint
from venom_module_academy.services.granite_operator.contract import file_digest
from venom_module_academy.services.layout import (
    CORE_ROOT,
    MODULE_ROOT,
    worker_pythonpath,
)
from venom_module_academy.services.model_worker_identity import MODEL_SERVICES
from venom_module_academy.services.remote_training.bundles import sha256
from venom_module_academy.services.remote_training.client import validate_run_id
from venom_module_academy.services.remote_training.host import load_host
from venom_module_academy.services.remote_training.lifecycle import (
    atomic_json,
    file_lock,
)
from venom_module_academy.training.scripts.academy.gemma_conversation_compare import (
    _completed_turn,
    fingerprint,
)


def dialogue(model, tokenizer, turns, config):
    import torch

    history = [{"role": "system", "content": config["system"]}]
    rows = []
    for user in turns:
        history.append({"role": "user", "content": user})
        encoded = tokenizer.apply_chat_template(
            history,
            tokenize=True,
            add_generation_prompt=True,
            return_tensors="pt",
            return_dict=True,
            enable_thinking=False,
        )
        inputs = {k: v.to("cuda") for k, v in encoded.items()}
        n = inputs["input_ids"].shape[1]
        limit = config["max_new_tokens"]
        if n + limit > config["context"]:
            raise ValueError("generation_context_overflow")
        with torch.inference_mode():
            result = model.generate(
                **inputs,
                max_new_tokens=limit,
                do_sample=False,
                use_cache=True,
                pad_token_id=tokenizer.eos_token_id,
            )
        ids = result[0, n:].tolist()
        answer = tokenizer.decode(ids, skip_special_tokens=True).strip()
        history.append({"role": "assistant", "content": answer})
        rows.append(
            {
                "user": user,
                "answer": answer,
                "cutoff": len(ids) == limit
                and ids[-1] not in tokenizer.all_special_ids,
            }
        )
    return rows


def generate(job, host, checkpoint, snapshot_result):
    import torch
    from peft import PeftModel, prepare_model_for_kbit_training
    from transformers import (
        AutoTokenizer,
        BitsAndBytesConfig,
        Gemma4UnifiedForConditionalGeneration,
    )

    snapshot = Path(host["snapshot"])
    if not torch.cuda.is_available():
        raise ValueError("gpu_required")
    weights = job["weights"]
    if weights["model"] != MODEL or weights["revision"] != REVISION:
        raise ValueError("snapshot_identity")
    for name, info in weights["files"].items():
        if (
            Path(name).name != name
            or (snapshot / name).is_symlink()
            or sha256(snapshot / name) != info["sha256"]
        ):
            raise ValueError("snapshot_changed")
    arms = _requested_arms(job)
    if (
        "candidate" in arms
        and verified_checkpoint(checkpoint, job["receipt"]["fingerprint"])
        != job["receipt"]
    ):
        raise ValueError("checkpoint_changed")
    torch.manual_seed(job["seed"])
    tokenizer = AutoTokenizer.from_pretrained(
        snapshot, local_files_only=True, trust_remote_code=False
    )
    model = Gemma4UnifiedForConditionalGeneration.from_pretrained(
        snapshot,
        local_files_only=True,
        trust_remote_code=False,
        dtype=torch.bfloat16,
        device_map={"": 0},
        attn_implementation="sdpa",
        quantization_config=BitsAndBytesConfig(
            load_in_4bit=True,
            bnb_4bit_quant_type="nf4",
            bnb_4bit_use_double_quant=True,
            bnb_4bit_compute_dtype=torch.bfloat16,
        ),
    )
    model = prepare_model_for_kbit_training(
        model, use_gradient_checkpointing=False
    ).eval()
    result = {
        "runtime": {
            k: importlib.metadata.version(k)
            for k in ("torch", "transformers", "peft", "bitsandbytes")
        },
        "gpu": torch.cuda.get_device_name(0),
        "python": sys.version,
        "evaluator": file_digest(Path(__file__)),
        "worker": file_digest(
            MODEL_SERVICES / "gemma4_operator" / "training_worker.py"
        ),
    }
    generation_seconds = 0.0
    for arm in arms:
        if arm == "candidate":
            model = PeftModel.from_pretrained(
                model, str(checkpoint), is_trainable=False, local_files_only=True
            ).eval()
        result[arm] = []
        for turns in job["questions"]:
            started = time.monotonic()
            result[arm].append(dialogue(model, tokenizer, turns, job))
            generation_seconds += time.monotonic() - started
            snapshot_result(result)
    result["generation_seconds"] = generation_seconds
    return result


def main():
    root = Path(sys.argv[1])
    host = load_host(root)
    if (
        host["execution"] != "remote"
        or Path(host["code_root"]).resolve() != CORE_ROOT
        or Path.cwd() != MODULE_ROOT
    ):
        raise ValueError("dedicated_remote_host_required")
    if os.path.abspath(sys.executable) != os.path.abspath(host["worker_python"]):
        if os.environ.get("VENOM_GEMMA_EVAL_REEXEC") == "1":
            raise ValueError("worker_interpreter_mismatch")
        os.environ["VENOM_GEMMA_EVAL_REEXEC"] = "1"
        os.environ["PYTHONPATH"] = worker_pythonpath(host["code_root"])
        os.execv(
            host["worker_python"],
            [
                host["worker_python"],
                "-m",
                "venom_module_academy.training.scripts.academy.gemma_vast_generate",
                str(root),
            ],
        )
    job = json.load(sys.stdin)
    run = validate_run_id(job["run_id"])
    if _requested_arms(job) == ("base",):
        path = root / "gemma-baselines" / run / "result" / "checkpoint"
        if not job.get("recover_only"):
            path.parents[1].mkdir(mode=0o700, parents=True, exist_ok=True)
    else:
        path = (
            root
            / "runs"
            / run
            / "attempts"
            / f"{int(job['attempt']):04d}"
            / "result"
            / "checkpoint"
        )
    output = _resume_or_generate(job, host, path, run)
    print(json.dumps(output, ensure_ascii=False))


_ARMS = ("base", "candidate")


def _envelope(digest, data, *, complete=False):
    return {
        "request_sha256": digest,
        "data": data,
        "sha256": fingerprint(data),
        "complete": complete,
    }


def _saved(path, digest):
    saved = json.loads(path.read_bytes())
    if saved["request_sha256"] != digest or saved["sha256"] != fingerprint(
        saved["data"]
    ):
        raise ValueError("generation_evidence_mismatch")
    return saved


def _requested_arms(job):
    if "base_only" in job:
        if (
            job["base_only"] is not True
            or "candidate_only" in job
            or "receipt" in job
            or "attempt" in job
        ):
            raise ValueError("invalid_baseline_request")
        return ("base",)
    return ("candidate",) if job.get("candidate_only") is True else _ARMS


def _snapshot(parts, digest, data):
    # The generator appends one conversation at a time, base before candidate.
    arm = "candidate" if data.get("candidate") else "base"
    index = len(data[arm]) - 1
    if index == 0 and (arm == "base" or "base" not in data):
        metadata = {k: v for k, v in data.items() if k not in _ARMS}
        atomic_json(parts / "metadata.json", _envelope(digest, metadata))
    row = {"arm": arm, "index": index, "turns": data[arm][index]}
    atomic_json(parts / f"{arm}-{index:04d}.json", _envelope(digest, row))


def _part_index(path):
    try:
        return int(path.stem.partition("-")[2])
    except ValueError:
        raise ValueError("generation_evidence_mismatch") from None


def _matches_panel(rows, questions):
    if not isinstance(rows, list) or len(rows) != len(questions):
        return False
    return all(
        isinstance(turns, list)
        and bool(turns)
        and all(_completed_turn(turn) for turn in turns)
        and [turn.get("user") for turn in turns] == expected
        for turns, expected in zip(rows, questions, strict=True)
    )


def _recover_arm(parts, digest, arm, expected):
    rows = []
    for path in sorted(parts.glob(f"{arm}-*.json"), key=_part_index):
        row = _saved(path, digest)["data"]
        index = _part_index(path)
        if (
            row["arm"] != arm
            or type(row["index"]) is not int
            or row["index"] != index
            or path.name != f"{arm}-{index:04d}.json"
            or index < len(rows)
        ):
            raise ValueError("generation_evidence_mismatch")
        if index > len(rows):
            # Preserve missing positions in a diagnostic partial response.
            if index >= expected:
                raise ValueError("generation_evidence_mismatch")
            rows.extend([None] * (index - len(rows)))
        rows.append(row["turns"])
    return rows


def _recover_parts(parts, digest, questions, arms=_ARMS):
    data = _saved(parts / "metadata.json", digest)["data"]
    for arm in arms:
        rows = _recover_arm(parts, digest, arm, len(questions))
        data[arm] = rows
    complete = bool(questions) and all(
        _matches_panel(data.get(arm), questions) for arm in arms
    )
    return _envelope(digest, data, complete=complete)


def _resume_or_generate(job, host, path, run):
    # Kept outside result/ so that a DEV snapshot can never change a sealed
    # training archive. Recovery is a read operation and needs no GPU lease.
    target = path.parents[1] / "gemma-dev.json"
    recover = job.pop("recover_only", False)
    digest = fingerprint(job)
    parts = target.with_suffix(".parts")
    if recover:
        if target.exists():
            return _saved(target, digest)
        return _recover_parts(
            parts, digest, job.get("questions", []), _requested_arms(job)
        )

    def snapshot(data):
        _snapshot(parts, digest, data)

    if not target.parent.is_dir():
        raise ValueError("attempt_missing")
    with file_lock(target.with_suffix(".lock"), blocking=False):
        if target.exists() or parts.exists():
            raise ValueError("generation_already_started")
        ledger = RuntimeAdmission.for_training_worker(Path(host["admission_db"]))
        lease = ledger.acquire(
            owner="gemma-evaluation", run_id=run, engine="gemma-evaluation", model=MODEL
        )
        try:
            parts.mkdir(mode=0o700)
            os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
            with contextlib.redirect_stdout(sys.stderr):
                output = generate(job, host, path, snapshot)
            envelope = _envelope(digest, output, complete=True)
            atomic_json(target, envelope)
            return envelope
        finally:
            lease.release()


if __name__ == "__main__":
    main()
