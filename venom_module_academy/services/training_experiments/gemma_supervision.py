"""Local stage supervision for one ephemeral Academy campaign.

The caller supplies a work deadline (cleanup reserve already subtracted) and
only supplies repair on stages whose result can safely be recovered or replayed.
A heartbeat describes controller liveness, never proof of remote progress.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import threading
import time
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

from venom_module_academy.services.remote_training.lifecycle import (
    atomic_json,
    file_lock,
)
from venom_module_academy.services.remote_training.paths import operator_path

from .retention import read_object

_STATUS = "supervision.json"
_PAUSE = "supervision-pause.json"
_COMMANDS = ("status", "pause", "resume", "repair", "stop")
_RECOVERABLE = frozenset(
    {
        "dependency_timeout",
        "weight_partial",
        "docker_unavailable",
        "ssh_lost",
        "remote_ssh_failed",
        "remote_ssh_timeout",
        "vast.ssh_failed",
        "vast.direct_ssh_not_ready",
        "vast.text_sandbox_unqualified.docker_run",
        "vast.text_sandbox_unqualified.docker_exec",
        "vast.text_sandbox_unqualified.ssh",
        "vast.text_sandbox_unqualified.timeout",
    }
)
_HEARTBEAT = 5.0


class Recoverable(RuntimeError):
    def __init__(self, code: str):
        if code not in _RECOVERABLE:
            raise ValueError("unrecognized_repair")
        self.code = code
        super().__init__(code)


def _reason(error: Exception) -> str:
    code = getattr(error, "code", None)
    if (
        isinstance(code, str)
        and code in _RECOVERABLE
        and getattr(error, "retryable", True)
    ):
        return code
    if isinstance(error, TimeoutError):
        return "timeout"
    if isinstance(error, InterruptedError):
        return "stopped"
    if isinstance(error, ValueError):
        return "validation"
    return "unclassified"


def command(root: Path, operation: str) -> dict:
    root = operator_path(root)
    if operation not in _COMMANDS:
        raise ValueError("unknown_operation")
    with file_lock(root / ".supervision-command.lock"):
        status = read_object(root / _STATUS)
        if operation == "status":
            campaign = (
                read_object(root / "state.json")
                if (root / "state.json").exists()
                else {}
            )
            return {
                **{
                    k: campaign[k]
                    for k in ("next_step", "billing", "cleanup", "cost_microusd")
                    if k in campaign
                },
                **status,
                "pause_requested": (root / _PAUSE).exists(),
                "stop_requested": (root / "stop.json").exists(),
            }
        request = {
            "requested_at": time.time(),
            "command": operation,
            "invocation": status["invocation"],
        }
        if operation == "stop":
            with file_lock(root / ".stop.lock"):
                if not (root / "stop.json").exists():
                    atomic_json(root / "stop.json", request)
        elif operation == "resume":
            (root / _PAUSE).unlink(missing_ok=True)
        elif operation == "pause":
            if not status["wait_seconds"]:
                raise ValueError("intervention_disabled")
            atomic_json(root / _PAUSE, request)
        elif status["state"] == "awaiting_repair":
            atomic_json(root / "supervision-repair.json", request)
        else:
            raise ValueError("repair_not_requested")
        atomic_json(root / "supervision" / f"command-{uuid4().hex}.json", request)
        return request


class Supervisor:
    def __init__(
        self,
        root: Path,
        deadline: float,
        clock=time.time,
        *,
        wait_seconds=0,
        latest_start=None,
        measured_start=None,
    ):
        self.root = operator_path(root)
        if not math.isfinite(deadline) or not 0 <= wait_seconds <= 300:
            raise ValueError("invalid_supervision_limits")
        self.clock = clock
        self.deadline = deadline
        self.wait_seconds = wait_seconds
        self.latest_start = latest_start or {}
        self.measured_start = measured_start
        self.history = self.root / "supervision"
        self.history.mkdir(mode=0o700, exist_ok=True)

    def _check(self):
        if (self.root / "stop.json").exists():
            raise InterruptedError("campaign_stopped")
        if self.clock() >= self.deadline:
            raise TimeoutError("campaign_work_deadline")

    def _publish(self, state: str, reason=None, *, heartbeat=False):
        now = self.clock()
        info = {
            **self.record,
            "at": now,
            "state": state,
            "reason": reason,
            "remaining_seconds": max(0, self.deadline - now),
        }
        if not heartbeat:
            self.sequence += 1
            atomic_json(
                self.history / f"{self.record['invocation']}-{self.sequence:03}.json",
                info,
            )
        atomic_json(self.root / _STATUS, info)

    def _execute(self, state, action, reason=None):
        self._check()
        stage = self.record["stage"]
        if state == "running" and stage in self.latest_start:
            latest = self.latest_start[stage]
            if self.measured_start and stage != "nf4":
                latest = min(latest, self.measured_start(stage))
            now = self.clock()
            self.record["latest_start"] = latest
            if now > latest:
                atomic_json(
                    self.root / "window-stop.json",
                    {
                        "stage": stage,
                        "at": now,
                        "latest_start": latest,
                        "shortfall_seconds": now - latest,
                    },
                )
                raise ValueError("campaign_gemma_window_exhausted")
        self._publish(state, reason)
        done = threading.Event()
        errors = []

        def pulse():
            while not done.wait(_HEARTBEAT):
                try:
                    self._publish(state, reason, heartbeat=True)
                except Exception as exc:
                    errors.append(exc)
                    return

        thread = threading.Thread(target=pulse, daemon=True)
        thread.start()
        try:
            result = action()
        finally:
            done.set()
            thread.join()
        if errors:
            raise RuntimeError("heartbeat_failed") from errors[0]
        self._check()
        return result

    def _wait(self, state, ready, reason=None):
        self._publish(state, reason)
        until = time.monotonic() + self.wait_seconds
        while True:
            self._check()
            remaining = min(until - time.monotonic(), self.deadline - self.clock())
            if remaining <= 0:
                raise TimeoutError("intervention_window_closed")
            if ready():
                return
            time.sleep(min(1, remaining))
            self._publish(state, reason, heartbeat=True)

    def _requested(self):
        request = self.root / "supervision-repair.json"
        if not request.exists():
            return False
        record = read_object(request)
        return (
            record.get("command") == "repair"
            and record.get("invocation") == self.record["invocation"]
        )

    def run(
        self,
        stage: str,
        action: Callable[[], Any],
        repair: Callable[[str], None] | None = None,
    ) -> Any:
        if not re.fullmatch(r"[a-z][a-z0-9_.-]{0,63}", stage):
            raise ValueError("invalid_supervision_stage")
        with file_lock(self.root / ".supervision.lock", blocking=False):
            self.record = dict(
                stage=stage,
                invocation=uuid4().hex,
                started_at=self.clock(),
                deadline=self.deadline,
                wait_seconds=self.wait_seconds,
                attempt=1,
            )
            self.sequence = 0
            try:
                pause = self.root / _PAUSE
                if pause.exists():
                    self._wait("paused", lambda: not pause.exists())
                try:
                    result = self._execute("running", action)
                except Exception as failure:
                    code = _reason(failure)
                    marker = self.history / f"repair-{stage}.json"
                    if (
                        not (repair and self.wait_seconds and code in _RECOVERABLE)
                        or marker.exists()
                    ):
                        raise
                    self._wait("awaiting_repair", self._requested, code)
                    atomic_json(marker, {**self.record, "reason": code})
                    self._execute("repairing", lambda: repair(code), code)
                    self.record["attempt"] = 2
                    result = self._execute("running", action)
            except Exception as error:
                self._publish("failed", _reason(error))
                raise
            self._publish("completed")
            return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("operation", choices=_COMMANDS)
    args = parser.parse_args(argv)
    print(json.dumps(command(args.root, args.operation), sort_keys=True))


if __name__ == "__main__":
    main()
