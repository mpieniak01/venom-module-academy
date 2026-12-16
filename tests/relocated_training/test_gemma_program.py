import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile

import pytest

from venom_module_academy.services.gemma4_operator.profile import MODEL
from venom_module_academy.training.scripts.academy import gemma_program as program


def write(path: Path, value) -> str:
    path.write_text(json.dumps(value), encoding="utf-8")
    return str(path)


def test_select_model_gap_from_sealed_studio_and_route_tool_issues(tmp_path):
    outcomes = [
        ("D1", "dialog", "011", True),
        ("S1", "stan", "111", False),
        ("R1", "redakcja", "101", False),
        ("R2", "redakcja", "110", False),
        ("F1", "narzędzia", "110", False),
    ]
    panel = tmp_path / "panel.jsonl"
    answers = tmp_path / "answers.jsonl"
    panel.write_text(
        "".join(
            json.dumps(
                {
                    "group": group,
                    "case_id": key,
                    "family_id": group + key,
                    "turns": ["a", "b", "c"],
                }
            )
            + "\n"
            for key, group, _, _ in outcomes
        )
    )
    answers.write_text(
        "".join(
            json.dumps(
                {
                    "case": key,
                    "turn": t,
                    "text": "a",
                    "events": [
                        {
                            "kind": "done",
                            "body": {
                                "finish_reason": "length"
                                if cutoff and t == 1
                                else "stop"
                            },
                        }
                    ],
                }
            )
            + "\n"
            for key, _, _, cutoff in outcomes
            for t in (1, 2, 3)
        )
    )
    for group in ("DR", "SF"):
        write(
            tmp_path / f"review-{group}.json",
            [
                {"case": k, "pass": bits, "critical": []}
                for k, _, bits, _ in outcomes
                if k[0] in group
            ],
        )
    write(
        tmp_path / "protocol.json",
        {
            "panel_sha256": program.sha256(panel),
            "studio_normal": True,
            "models": {"12B": "gemma"},
            "digests": {"12B": "model-digest"},
        },
    )
    write(
        tmp_path / "gate.json",
        {
            "proofs": {
                name: program.sha256(tmp_path / name) for name in program._PROOFS
            },
            "disputes": [],
            "groups": {"D": 0, "S": 1, "R": 0, "F": 0},
            "cases": 1,
            "turns": 11,
            "critical": {},
            "timing": False,
            "status": "STOP",
            "unrounded_ms": {"median": 638.7, "p90": 1000},
        },
    )
    gate = tmp_path / "gate.json"
    original_gate_sha = program.sha256(gate)
    read_bytes = Path.read_bytes

    def change_file_after_read(path):
        content = read_bytes(path)
        if path == gate:
            path.write_bytes(content + bytes([10]))
        return content

    with patch.object(Path, "read_bytes", change_file_after_read):
        result = program.recommend(tmp_path)
    assert result["studio_gate_sha256"] == original_gate_sha
    assert program.sha256(gate) != original_gate_sha
    assert result["focus"] == "redakcja"
    assert result["lost_before_final"]["redakcja"] == 1
    assert result["product_review"] == {
        "truncated_conversations": 1,
        "tools_and_grounding": 1,
    }
    panel.write_text(panel.read_text() + "\n")
    with pytest.raises(ValueError, match="studio_evidence_unresolved"):
        program.recommend(tmp_path)


def test_pair_separates_final_and_uses_real_sampler_exposure(tmp_path, monkeypatch):
    def row(family, user, labels=(31,)):
        return {
            "problem_group": family,
            "messages": [{"role": "user", "content": user}],
            "labels": labels,
        }

    def mock_arm(source, encoded_path, profile):
        del profile
        train = {
            "control.json": [
                row("room", "Zarezerwuj salę 10"),
                row("near", "Wskaż dojazd"),
            ],
            "candidate.json": [
                row("room", "Zarezerwuj salę 10"),
                row("letter", "Napisz zawiadomienie"),
            ],
        }[source.name]
        return (
            {"train": train, "validation": [row("validation", "Dodaj dopisek")]},
            {"train": train},
            {
                "encoding_identity": "1" * 64,
                "source_sha256": program.sha256(source),
                "encoded_sha256": program.sha256(encoded_path),
            },
        )

    for file in (
        "control.json",
        "candidate.json",
        "control-encoded.json",
        "candidate-encoded.json",
    ):
        write(tmp_path / file, {})
    panels = {}
    for split, content in {
        "dev": "Zmień harmonogram",
        "confirmation": "Pokaż ograniczenie",
        "final": "Podsumuj przelew",
    }.items():
        panels[split] = write(
            tmp_path / f"{split}.json",
            [{"id": split, "family_id": split, "turns": [content]}],
        )
    spec = {
        **panels,
        "updates": 2,
        "accumulation": 1,
        "seed": 17,
        "max_supervised_token_difference": 0,
        "focus": write(
            tmp_path / "focus.json",
            {"kind": "gemma_program_focus", "focus": "redakcja"},
        ),
        "profile": str(tmp_path / "gemma-profile.json"),
        **{
            arm: {
                "source": str(tmp_path / f"{arm}.json"),
                "encoded": str(tmp_path / f"{arm}-encoded.json"),
                "parent": "a" * 40,
            }
            for arm in ("control", "candidate")
        },
    }
    monkeypatch.setattr(
        program.GemmaProfile,
        "load",
        lambda _: SimpleNamespace(model=MODEL, identity=lambda: {"model": MODEL}),
    )
    monkeypatch.setattr(program, "load_arm", mock_arm)
    pilot = program.prepare_dev_pilot(
        {key: value for key, value in spec.items() if key not in {"confirmation", "final"}}
    )
    assert pilot["next_stage"] == "remote_dev_pilot"
    assert pilot["panel_sha256"] == {"dev": program.sha256(Path(panels["dev"]))}
    result = program.prepare(spec)
    assert result["exposure"]["control"]["supervised_tokens"] == 2
    assert result["exposure"]["candidate"] == result["exposure"]["control"]
    assert result["panel_sha256"]["final"] == program.sha256(Path(panels["final"]))
    assert "Podsumuj przelew" not in repr(result)
    with (
        patch.object(
            program,
            "_exposure",
            side_effect=[{"supervised_tokens": 100}, {"supervised_tokens": 121}],
        ),
        pytest.raises(ValueError, match="program_supervised_exposure_differs"),
    ):
        program.prepare(spec)
    write(
        Path(panels["final"]),
        [{"id": "other", "family_id": "new", "turns": ["zarezerwuj salę 25"]}],
    )
    with pytest.raises(ValueError, match="program_split_overlap"):
        program.prepare(spec)


def test_program_cannot_be_submitted_with_another_dose_or_panel(tmp_path, monkeypatch):
    manifest = {
        "identity": {
            "model": MODEL,
            "revision": "a" * 40,
            "encoding_sha256": "b" * 64,
            "limits": {"max_updates": 21},
        }
    }
    archive = tmp_path / "input.zip"
    with ZipFile(archive, "w") as bundle:
        bundle.writestr("payload/profile.json", "{}")
    monkeypatch.setattr(
        program,
        "recipe_from_identity",
        lambda _: SimpleNamespace(
            seed=7,
            accumulation=2,
            row_order=program.FamilyEpochOrder.policy,
        ),
    )
    panel = tmp_path / "dev.json"
    write(panel, [])
    pair = {
        "kind": "gemma_program_pair",
        "model": {"model": MODEL, "revision": "a" * 40},
        "parent": "a" * 40,
        "seed": 7,
        "accumulation": 2,
        "inputs": {"candidate": {"encoding_identity": "b" * 64}},
        "exposure": {"candidate": {"updates": 21}},
        "panel_sha256": {"dev": program.sha256(panel)},
    }
    program.bind_arm(pair, "candidate", manifest, archive, panel)
    manifest["identity"]["limits"]["max_updates"] = 20
    with pytest.raises(ValueError, match="program_remote_job_differs"):
        program.bind_arm(pair, "candidate", manifest, archive, panel)
    manifest["identity"]["limits"]["max_updates"] = 21
    write(panel, [{"id": "changed"}])
    with pytest.raises(ValueError, match="program_remote_job_differs"):
        program.bind_arm(pair, "candidate", manifest, archive, panel)


def execution_assumptions():
    local = dict(
        evidence="stub qualification",
        qualified=True,
        startup_seconds=120,
        verify_seconds=60,
        seconds_per_turn=9,
        seconds_per_update=23,
        collect_seconds=90,
        close_seconds=30,
        hourly_microusd=40_000,
    )
    vast = dict(
        **{
            **local,
            "startup_seconds": 300,
            "verify_seconds": 150,
            "seconds_per_turn": 6,
            "seconds_per_update": 13,
            "collect_seconds": 180,
            "close_seconds": 90,
            "hourly_microusd": 446_667,
        },
        download_mbps=200,
        upload_mbps=50,
        transfer_microusd=126_667,
    )
    return dict(
        max_wall_seconds=3600,
        max_vast_seconds=3600,
        max_vast_microusd=1_000_000,
        max_total_microusd=1_050_000,
        review_seconds=360,
        review_microusd=50_000,
        local=local,
        vast=vast,
    )


@pytest.mark.parametrize(
    ("mbps", "vast_budget", "local_qualified", "vast_qualified", "target", "block"),
    [
        (200, 1_000_000, True, True, "local", "vast_useful_time_not_majority"),
        (500, 1_000_000, True, True, "vast", None),
        (500, 550_000, True, True, "local", "vast_budget"),
        (500, 1_000_000, True, False, "local", None),
        (500, 1_000_000, False, False, None, None),
    ],
)
def test_gemma_execution_selection(
    mbps, vast_budget, local_qualified, vast_qualified, target, block
):
    from venom_module_academy.training.scripts.academy.gemma_execution_plan import (
        Estimates,
        Workload,
        decide,
    )

    inputs = execution_assumptions()
    inputs["max_vast_microusd"] = vast_budget
    inputs["local"]["qualified"] = local_qualified
    inputs["vast"].update(download_mbps=mbps, qualified=vast_qualified)
    result = decide(
        Workload(23_951_734_406, 809_499, 24, 36, 36), Estimates.model_validate(inputs)
    )
    assert result["target"] == target
    assert result["execution_authorized"] is False
    vast = result["options"]["vast"]
    assert vast["stages"]["download_weights"]["seconds"] == {200: 959, 500: 384}[mbps]
    assert vast["blockers"] == ([block] if block else [])
    assert vast["workload_seconds"] == 1368
    assert vast["wall_seconds"] == vast["runtime_seconds"] + 360
    assert vast["total_microusd"] == sum(s["microusd"] for s in vast["stages"].values())


def test_gemma_execution_plan_reads_only_pilot_metadata_and_is_repeatable(
    monkeypatch, tmp_path
):
    model = {"model": MODEL, "revision": "b" * 40}
    preflight = {
        **model,
        "bundles": {"control": {"bytes": 40}, "candidate": {"bytes": 80}},
        "dev": {"turns": 24},
        "dose": {"control": {"updates": 33}, "candidate": {"updates": 36}},
        "budget": {
            "ceiling_microusd": 1_050_000,
            "vast_lease_microusd": 1_000_000,
            "each_of_two_reviews_microusd": 25_000,
        },
    }
    write(tmp_path / "preflight.json", preflight)
    write(
        tmp_path / "weights.json",
        {**model, "files": {"model.safetensors": {"bytes": 23_951_734_406}}},
    )
    estimates = write(tmp_path / "estimates.json", execution_assumptions())
    output = tmp_path / "plan.json"
    monkeypatch.setattr(
        "sys.argv",
        [
            "gemma_program", "--execution-plan", str(tmp_path),
            "--estimates", estimates, "--output", str(output),
        ],
    )
    program.main()
    original = output.read_bytes()
    result = json.loads(original)
    assert result["target"] == "local"
    assert result["workload"]["control_updates"] == 33
    assert result["workload"]["bundle_bytes"] == 120
    program.main()
    assert output.read_bytes() == original
    preflight["budget"]["vast_lease_microusd"] = 500_000
    write(tmp_path / "preflight.json", preflight)
    with pytest.raises(ValueError, match="execution_plan_pilot_budget_mismatch"):
        program.main()
