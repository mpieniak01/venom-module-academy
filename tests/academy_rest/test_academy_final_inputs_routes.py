import json
from types import SimpleNamespace

from venom_module_academy.api.routes import academy_experiment_campaigns as routes
from venom_module_academy.services.remote_training.lifecycle import atomic_json
from venom_module_academy.services.training_experiments import local_campaign_final
from venom_module_academy.services.training_experiments.profiles import digest
from venom_module_academy.services.training_experiments.remote_text_qualification import (
    QualificationInputs,
)
from venom_module_academy.training.scripts.academy.campaigns import main
from venom_module_academy.training.scripts.academy.omni_pl_chat_data import write_jsonl


def _dev_case():
    return {
        "record_id": "dev",
        "group_id": "dev-family",
        "split": "dev",
        "language": "pl",
        "messages": [{"role": "user", "content": "Podaj dzień."}],
        "task": "dialogue",
        "criteria": [
            {"id": "correct", "kind": "content", "description": "Right answer"}
        ],
    }


def _holdout_paths(tmp_path, *, overlap=False, unknown=False, size=1):
    train = tmp_path / "train.jsonl"
    dev = tmp_path / "dev.jsonl"
    final = tmp_path / "holdout.jsonl"
    calibration = tmp_path / "judge.json"
    train_row = {
        "record_id": "train",
        "group_id": "train-family",
        "split": "train",
        "language": "pl",
        "messages": [
            {"role": "user", "content": "Podaj tydzień."},
            {"role": "assistant", "content": "Siedem dni."},
        ],
        "supervision": [1],
        "quality_status": "accepted",
        "source_repo": "authored",
        "source_revision": "frozen",
        "source_record_id": "train",
        "license": "CC0",
        "review_note": "approved",
    }
    dev_row = _dev_case()
    holdout = {
        **dev_row,
        "record_id": "pilot",
        "group_id": "dev-family" if overlap else "pilot-family",
        "split": "pilot",
        "messages": [{"role": "user", "content": "Podaj miesiąc."}],
    }
    write_jsonl(train, [train_row])
    write_jsonl(dev, [dev_row])
    holdout_cases = [
        holdout
        if not index
        else {
            **holdout,
            "record_id": f"pilot-{index}",
            "messages": [{"role": "user", "content": f"Zadanie {index}."}],
        }
        for index in range(size)
    ]
    write_jsonl(final, holdout_cases)
    grade = {
        "criteria": {"correct": True},
        "polish_ok": True,
        "natural_ok": True,
        "critical_error": False,
        "reason": "Verified by reviewer",
    }
    fallback = {**grade, "criteria": {"correct": False}, "reason": "Rejected"}
    outputs = (
        {"bad": fallback}
        if unknown
        else {
            "bad": fallback,
            "good": grade,
            "critical": {**fallback, "critical_error": True},
        }
    )
    atomic_json(
        calibration,
        {
            "schema_version": 1,
            "judge": "exact-v1",
            "dev_sha256": digest(final),
            "reviewer": "Operator",
            "cases": {
                case["record_id"]: {"outputs": outputs, "fallback": fallback}
                for case in holdout_cases
            },
        },
    )
    snapshot = tmp_path / "snapshot"
    snapshot.mkdir()
    venv = tmp_path / "venv"
    (venv / "bin").mkdir(parents=True)
    (venv / "bin" / "python").touch()
    return QualificationInputs(
        train=train,
        dev=dev,
        final_test=final,
        calibration=calibration,
        snapshot=snapshot,
        training_venv=venv,
        max_seconds=60,
    )


def test_final_inputs_api_and_cli_share_private_registry(tmp_path, monkeypatch, capsys):
    spec = _holdout_paths(tmp_path, size=3)
    academy = tmp_path / "academy"
    local_campaign_final.register_inputs(academy, "fresh", spec.model_dump(mode="json"))
    payload = tmp_path / "inputs.json"
    atomic_json(payload, spec.model_dump(mode="json"))
    main(["--root", str(academy), "register-final", "second", str(payload)])
    registered = json.loads(capsys.readouterr().out)
    assert registered["inputs_id"] == "second"
    main(["--root", str(academy), "final-inputs"])
    cli = json.loads(capsys.readouterr().out)
    monkeypatch.setattr(
        routes, "experiment_service", lambda: SimpleNamespace(root=academy)
    )
    assert (
        routes.final_inputs()
        == cli
        == {"inputs": local_campaign_final.list_inputs(academy)}
    )
