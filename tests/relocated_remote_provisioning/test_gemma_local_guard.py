"""Exercise the process watchdog without calling Vast or starting a timer."""

from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from venom_module_academy.services.training_experiments import gemma_vast_local as local


@pytest.fixture
def setup_guard(tmp_path, monkeypatch):
    stage = tmp_path / "stage"
    stage.mkdir()
    (stage / "academy.commit").write_text("a" * 40)
    rental = Mock()
    rental._service.return_value = nullcontext(rental)
    rental._plan.return_value = SimpleNamespace(
        checksum="sealed",
        finish_policy="destroy",
        plan_id="plan",
        assessment=SimpleNamespace(offer={"machine_id": 21, "host_id": 34}),
    )
    rental.journal.record.return_value = SimpleNamespace(instance_id=12)
    assignment = dict(
        commit="a" * 40,
        binding={"plan_id": "plan"},
        machine_id=21,
        host_id=34,
        deadline_unix=3000,
        lease_sha256="sealed",
    )
    monkeypatch.setattr(local.time, "time", lambda: 1000)
    monkeypatch.setattr(local.subprocess, "run", Mock())
    return local.LocalGuard(rental, stage), assignment


def test_prepaid_only(setup_guard):
    guard, a = setup_guard
    client = guard.rental.client
    client._request.return_value = {
        "billing_creditonly": 1,
        "autobill_amount": None,
        "autobill_threshold": None,
    }
    assert guard("check", a)["scope"] == "local_process"
    client._request.return_value["autobill_amount"] = 10
    with pytest.raises(ValueError, match="credit_only_required"):
        guard("check", a)


def test_timer_waits_for_collector_and_remote_evidence(setup_guard, monkeypatch):
    guard, assignment = setup_guard
    guard("arm", assignment)
    path, digest = local.subprocess.run.call_args_list[0].args[0][-2:]
    monkeypatch.setattr(local.time, "time", lambda: 2900)
    monkeypatch.setattr(local.VastTextRental, "from_settings", lambda: guard.rental)
    output = guard.run_root / "vast/control"
    output.mkdir(parents=True)
    local.worker.atomic_json(output / "assignment.json", assignment)
    with local.worker.file_lock(output / "collect.lock"):
        with pytest.raises(ValueError, match="collection_active"):
            local.watchdog(path, digest)
    candidate = output.parent / "candidate"
    candidate.mkdir()
    local.worker.atomic_json(candidate / "train-intent.json", {"stage": "train"})
    with pytest.raises(ValueError, match="preservation_required"):
        local.watchdog(path, digest)
    assert not (output / "release-intent.json").exists()
    guard.rental._cleanup.assert_not_called()


def test_scoped_timer(setup_guard, monkeypatch):
    guard, a = setup_guard
    result = guard("arm", a)
    cmd = local.subprocess.run.call_args_list[0].args[0]
    assert "--on-active=1825s" in cmd
    assert result["timer"] + ".timer" == local.subprocess.run.call_args.args[0][-1]
    path, digest = cmd[-2:]
    monkeypatch.setattr(local.VastTextRental, "from_settings", lambda: guard.rental)
    with pytest.raises(ValueError, match="guard_not_due"):
        local.watchdog(path, digest)
    monkeypatch.setattr(local.time, "time", lambda: 2900)
    with pytest.raises(ValueError, match="guard_not_due"):
        local.watchdog(path, "wrong")
    guard.rental._cleanup.assert_not_called()
    with pytest.raises(ValueError, match="guard_assignment_missing"):
        local.watchdog(path, digest)
    output = guard.run_root / "vast/control"
    output.mkdir(parents=True)
    local.worker.atomic_json(output / "assignment.json", a)
    local.watchdog(path, digest)
    guard.rental._cleanup.assert_called_once_with(
        guard.rental, guard.rental._plan.return_value, 12
    )


@pytest.mark.parametrize(
    "change",
    [
        dict(machine_id=20),
        dict(host_id=35),
        dict(instance_id=10),
        dict(lease_sha256="other"),
    ],
)
def test_watchdog_refuses_another_assignment(setup_guard, change):
    guard, a = setup_guard
    with pytest.raises(ValueError):
        guard("close", dict(a, **change))
    guard.rental._cleanup.assert_not_called()


def test_unqualified_boot_cleanup(setup_guard):
    guard, a = setup_guard
    guard.rental.journal.record.return_value = SimpleNamespace(instance_id=None)
    guard.rental.reconcile.return_value = SimpleNamespace(instance_id=12)
    assert guard("close", dict(a, instance_id=12))["closed"]
    guard.rental._cleanup.assert_called_once()


def test_bootstrap_pins_ssh_separately_from_uploads(setup_guard, monkeypatch):
    from hashlib import sha256
    from unittest.mock import MagicMock

    guard, assignment = setup_guard
    plan = guard.rental._plan.return_value
    known = guard.stage.parent / "secrets" / "known_hosts"
    known.parent.mkdir()
    known.write_bytes(b"synthetic host")
    plan.ssh_known_hosts = str(known)
    record = SimpleNamespace(instance_id=12, instance={})
    guard.rental.reconcile.return_value = record
    monkeypatch.setattr(
        local,
        "inspect",
        lambda *a, **k: {"facts": {"disk": {"free_bytes": 100000000000}}},
    )
    monkeypatch.setattr(local, "ssh_args", lambda *a: ["ssh"])
    check = Mock()
    monkeypatch.setattr(local.lease, "_check_trust", check)
    popen = MagicMock()
    popen.return_value.__enter__.return_value.returncode = 0
    popen.return_value.__enter__.return_value.poll.return_value = 0
    monkeypatch.setattr(local.select, "select", lambda *args: ([1], [], []))
    monkeypatch.setattr(local.os, "read", Mock(side_effect=[b"host-ready\n", b""]))
    monkeypatch.setattr(local.subprocess, "Popen", popen)
    for name in (
        "uv",
        "academy.pack",
        "core.pack",
        "core.commit",
        "weights.json",
        "Dockerfile",
        "bootstrap.sh",
    ):
        (guard.stage / name).write_bytes(b"test")
    host = guard("prepare", dict(assignment, instance_id=12))["host"]
    digest = sha256(known.read_bytes()).hexdigest()
    check.assert_called_once_with(plan, record, digest)
    assert host["known_hosts_sha256"] == digest
    assert "known_hosts" not in repr(popen.call_args_list)
    assert '"stage": "host-ready"' in (guard.run_root / "plan.log").read_text()


@pytest.mark.parametrize(
    "fault",
    ["truncated", "range_refused", "corrupt", "permanent", "cached", "large_corrupt"],
)
def test_recover_weight(tmp_path, fault):
    import hashlib
    from pathlib import Path
    from types import SimpleNamespace
    from textwrap import dedent

    script = (
        Path(local.__file__).parents[2]
        / "training/scripts/remote_training_host/gemma_bootstrap.sh"
    ).read_text()
    block = dedent(
        script[
            script.index(" partial=path.with_name") : script.index(' print("verified"')
        ]
    )
    path = tmp_path / "test.bin"
    if fault == "cached":
        path.write_bytes(b"good")
    if fault == "range_refused":
        (tmp_path / "test.bin.part").write_bytes(b"g")
    calls = []

    def download(args):
        calls.append("-C" in args)
        target = Path(args[args.index("-o") + 1])
        if len(calls) == 1 and fault == "range_refused":
            return SimpleNamespace(returncode=33)
        if len(calls) == 1 and fault == "truncated":
            target.write_bytes(b"g")
            return SimpleNamespace(returncode=18)
        if fault == "permanent" or (len(calls) == 1 and fault == "corrupt"):
            target.write_bytes(b"fail")
        else:
            target.write_bytes(target.read_bytes() + b"ood" if calls[-1] else b"good")
        return SimpleNamespace(returncode=0)

    info = {"bytes": 4, "sha256": hashlib.sha256(b"good").hexdigest()}
    env = dict(
        path=path,
        name=path.name,
        info=info,
        files={},
        url="fixture",
        hashlib=hashlib,
        subprocess=SimpleNamespace(run=download),
    )
    if fault == "large_corrupt":
        # A sparse file and a fake digest avoid moving or hashing real weights.
        info["bytes"] = 1024**3
        with (tmp_path / "test.bin.part").open("wb") as stream:
            stream.truncate(info["bytes"])
        env["hashlib"] = Mock()
        with pytest.raises(RuntimeError, match="redownload_blocked"):
            exec(block, env)
        assert not calls
        return
    if fault == "permanent":
        with pytest.raises(RuntimeError, match="verification_failed"):
            exec(block, env)
        assert not path.exists() and len(calls) == 3
    else:
        exec(block, env)
        assert path.read_bytes() == b"good"
        assert (
            calls
            == {
                "cached": [],
                "range_refused": [True, False],
                "truncated": [False, True],
                "corrupt": [False, False],
            }[fault]
        )


def test_bootstrap_repairs_docker_before_weights(tmp_path):
    import subprocess
    from pathlib import Path

    script = (
        Path(local.__file__).parents[2]
        / "training/scripts/remote_training_host/gemma_bootstrap.sh"
    ).read_text()
    start = script.index("if ! check_sandbox;")
    end = script.index("echo sandbox-qualified", start)
    assert end < script.index("partial=path.with_name")
    fake = """set -eu
check_sandbox() { echo check; test -f ready; }
docker() { return 1; }
systemctl() { echo "$*"; touch ready; }
"""
    result = subprocess.run(
        ["bash", "-c", fake + script[start:end]],
        cwd=tmp_path,
        text=True,
        capture_output=True,
        check=True,
    )
    assert result.stdout.splitlines() == [
        "check",
        "repair-docker-service",
        "start docker",
        "check",
    ]


def test_progress_sanitizes_and_tracks_transfer(tmp_path):
    import json

    progress = local._Progress(tmp_path / "plan.log")
    for record in (
        b"secret=https://secret",
        b'{"stage":"docker_ps","provider":"secret"}',
        b'{"stage":"secret"}',
        b"weights-start 100",
        b"weights-progress 11",
        b"weights-chunk 16 18",
        b"weights-progress 10",
        b"weights-chunk 27 0",
        b"weights-verified 100 57",
    ):
        progress.consume(record)
    text = progress.path.read_text()
    assert "secret" not in text
    rows = [json.loads(line) for line in text.splitlines()]
    assert rows[0]["stage"] == "sandbox-failed-docker_ps"
    assert [row["downloaded_bytes"] for row in rows[1:]] == [0, 11, 16, 26, 43, 43]
    assert rows[-1]["reused_bytes"] == 57 and rows[-1]["expected_bytes"] == 100


def test_run_root_stop_before_any_remote_call(setup_guard, tmp_path):
    guard, a = setup_guard
    run = tmp_path / "campaign"
    run.mkdir()
    (run / "stop.json").write_text("{}")
    with pytest.raises(ValueError, match="bootstrap_stopped"):
        local.LocalGuard(guard.rental, guard.stage, run_root=run).prepare(a)
    guard.rental.reconcile.assert_not_called()
    assert (run / "plan.log").is_file()


@pytest.mark.parametrize("stop_requested", [True, False])
def test_interrupt_stream(tmp_path, stop_requested):
    stop = tmp_path / "stop.json"
    if stop_requested:
        stop.touch()
    with pytest.raises(
        ValueError,
        match="bootstrap_stopped" if stop_requested else "bootstrap_deadline",
    ):
        local._stream(Mock(), Mock(), stop, 0)
