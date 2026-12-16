from types import SimpleNamespace
import json
from unittest.mock import Mock

import pytest

from venom_module_academy.services.training_experiments import gemma_supervision as sup


def supervisor(root, wait=10):
    return sup.Supervisor(root, 120, clock=lambda: 100, wait_seconds=wait)


def test_redacted_repair_and_retry_once_after_explicit_command(tmp_path, monkeypatch):
    action = Mock(side_effect=[sup.Recoverable("ssh_lost"), {"passed": False}])
    repair = Mock()

    def approve(delay):
        assert sup.command(tmp_path, "status")["state"] == "awaiting_repair"
        sup.command(tmp_path, "repair")

    monkeypatch.setattr(sup.time, "sleep", approve)
    assert supervisor(tmp_path).run("probe", action, repair) == {"passed": False}
    assert action.call_count == 2
    repair.assert_called_once_with("ssh_lost")
    assert sup.command(tmp_path, "status")["attempt"] == 2
    action.side_effect = sup.Recoverable("ssh_lost")
    with pytest.raises(sup.Recoverable):
        supervisor(tmp_path).run("probe", action, repair)
    assert action.call_count == 3
    assert repair.call_count == 1


def test_repair_does_not_repeat_after_failure(tmp_path, monkeypatch):
    action = Mock(side_effect=sup.Recoverable("dependency_timeout"))
    repair = Mock()
    monkeypatch.setattr(
        sup.time, "sleep", lambda delay: sup.command(tmp_path, "repair")
    )
    with pytest.raises(sup.Recoverable):
        supervisor(tmp_path).run("bootstrap", action, repair)
    assert action.call_count == 2 and repair.call_count == 1
    assert sup.command(tmp_path, "status")["state"] == "failed"


def test_repair_failure_preserves_cause_without_recording_text(tmp_path, monkeypatch):
    action = Mock(side_effect=sup.Recoverable("weight_partial"))
    repair = Mock(side_effect=RuntimeError("secret_value"))
    monkeypatch.setattr(
        sup.time, "sleep", lambda delay: sup.command(tmp_path, "repair")
    )
    with pytest.raises(RuntimeError, match="secret_value"):
        supervisor(tmp_path).run("weights", action, repair)
    assert action.call_count == 1
    for path in tmp_path.rglob("*.json"):
        assert "secret_value" not in path.read_text()


def test_pause_at_boundary_and_resume_then_stop(tmp_path, monkeypatch, capsys):
    guard = supervisor(tmp_path)
    guard.run("start", lambda: sup.command(tmp_path, "pause"))

    def resume(delay):
        assert sup.command(tmp_path, "status")["state"] == "paused"
        sup.command(tmp_path, "resume")

    monkeypatch.setattr(sup.time, "sleep", resume)
    guard.run("weights", lambda: True)
    sup.main([str(tmp_path), "status"])
    assert json.loads(capsys.readouterr().out)["state"] == "completed"
    sup.command(tmp_path, "stop")
    action = Mock()
    with pytest.raises(InterruptedError):
        guard.run("training", action)
    action.assert_not_called()


def test_no_wait_or_repair_by_default(tmp_path):
    action = Mock(side_effect=sup.Recoverable("docker_unavailable"))
    repair = Mock()
    with pytest.raises(sup.Recoverable):
        supervisor(tmp_path, wait=0).run("qualification", action, repair)
    assert action.call_count == 1
    repair.assert_not_called()
    for op in ("repair", "pause", "invalid"):
        with pytest.raises(ValueError):
            sup.command(tmp_path, op)


def test_no_retry_model_result_or_validation(tmp_path):
    repair = Mock()
    guard = supervisor(tmp_path)
    assert guard.run("score", lambda: False, repair) is False
    with pytest.raises(ValueError):
        guard.run("validate", Mock(side_effect=ValueError("ssh_lost")), repair)
    repair.assert_not_called()
    with pytest.raises(ValueError):
        sup.Recoverable("invalid")
    with pytest.raises(ValueError):
        guard.run("../invalid", Mock())
    with pytest.raises(ValueError):
        supervisor(tmp_path, wait=301)


def test_stale_repair_and_deadline(tmp_path, monkeypatch):
    guard = supervisor(tmp_path)
    action = Mock(side_effect=sup.Recoverable("ssh_lost"))
    repair = Mock()
    sup.atomic_json(
        tmp_path / "supervision-repair.json", dict(invocation="stale", command="repair")
    )
    monkeypatch.setattr(
        sup.time, "sleep", lambda delay: setattr(guard, "clock", lambda: 120)
    )
    with pytest.raises(TimeoutError, match="work_deadline"):
        guard.run("weights", action, repair)
    repair.assert_not_called()
    assert sup.command(tmp_path, "status")["reason"] == "timeout"


def test_heartbeat_during_action(tmp_path, monkeypatch):
    from threading import Event

    seen = Event()
    guard = supervisor(tmp_path)
    publish = guard._publish

    def track(*args, **kwargs):
        publish(*args, **kwargs)
        if kwargs.get("heartbeat"):
            seen.set()

    monkeypatch.setattr(guard, "_publish", track)
    monkeypatch.setattr(sup, "_HEARTBEAT", 0.005)
    assert guard.run("probe", lambda: seen.wait(2))
    assert len(list((tmp_path / "supervision").glob("*.json"))) == 2


def test_intervention_expiry_does_not_restart_or_clear_stop(tmp_path, monkeypatch):
    action = Mock(side_effect=sup.Recoverable("ssh_lost"))
    repair = Mock()
    ticks = iter([10, 11, 30])
    monkeypatch.setattr(
        sup,
        "time",
        SimpleNamespace(
            monotonic=lambda: next(ticks), time=lambda: 100, sleep=lambda delay: None
        ),
    )
    with pytest.raises(TimeoutError, match="intervention_window_closed"):
        supervisor(tmp_path).run("weights", action, repair)
    assert action.call_count == 1
    repair.assert_not_called()
    sup.atomic_json(tmp_path / "stop.json", {"reason": "external_stop"})
    sup.command(tmp_path, "stop")
    assert sup.read_object(tmp_path / "stop.json") == {"reason": "external_stop"}


def test_heartbeat_write_failure_is_not_silently_ignored(tmp_path, monkeypatch):
    from threading import Event

    seen = Event()
    guard = supervisor(tmp_path)
    publish = guard._publish

    def track(*args, **kwargs):
        if kwargs.get("heartbeat"):
            seen.set()
            raise OSError("private_path")
        publish(*args, **kwargs)

    monkeypatch.setattr(guard, "_publish", track)
    monkeypatch.setattr(sup, "_HEARTBEAT", 0.005)
    with pytest.raises(RuntimeError, match="heartbeat_failed"):
        guard.run("probe", lambda: seen.wait(2))
    assert sup.command(tmp_path, "status")["state"] == "failed"
