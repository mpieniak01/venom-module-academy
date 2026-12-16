"""Controller-side process watchdog and dedicated Vast VM bootstrap for Academy."""

import json
import math
import re
import select
import os
import subprocess
import sys
import time
from pathlib import Path

from venom_core.services.vast_environments.ssh import inspect, ssh_args
from venom_core.infrastructure.providers.vast.client import VastError
from venom_module_academy.services.layout import CORE_ROOT, MODULE_ROOT
from .gemma_vast_executor import (
    LOCAL_GUARD_CLOSE_SECONDS,
    _require,
    fingerprint,
    lease,
    read_object,
    worker,
    operator_path,
)
from .remote_text_vast import VastTextRental


def bound(rental, assignment):
    plan = rental._plan(assignment["binding"]["plan_id"])
    _require(
        plan.checksum == assignment["lease_sha256"]
        and plan.finish_policy == "destroy"
        and all(
            plan.assessment.offer[k] == assignment[k] for k in ("host_id", "machine_id")
        ),
        "guard_plan_changed",
    )
    return plan


def close(rental, assignment):
    plan = bound(rental, assignment)
    with rental._service() as env:
        record = rental.journal.record(plan.plan_id)
        if record.instance_id is None:
            record = env.reconcile(plan.plan_id)
        if record.instance_id is None and record.state in {"failed", "planned"}:
            return
        _require(
            type(record.instance_id) is int
            and record.instance_id == assignment.get("instance_id", record.instance_id),
            "guard_instance_changed",
        )
        _require(
            rental._cleanup(env, plan, record.instance_id), "guard_cleanup_pending"
        )


def watchdog(path, digest):
    assignment = read_object(operator_path(path))
    _require(
        fingerprint(assignment) == digest
        and time.time() >= assignment["deadline_unix"] - 180,
        "guard_not_due",
    )
    output = operator_path(path).parent / "vast" / "control"
    _require((output / "assignment.json").is_file(), "guard_assignment_missing")
    _require(
        read_object(output / "assignment.json") == assignment,
        "guard_assignment_changed",
    )
    worker.seal_release(output, assignment["binding"])
    if (output / "instance.json").exists():
        assignment = {
            **assignment,
            "instance_id": read_object(output / "instance.json")["instance_id"],
        }
    for attempt in range(10):
        try:
            close(VastTextRental.from_settings(), assignment)
            return
        except (VastError, OSError, ValueError):
            if attempt == 9:
                raise
            time.sleep(15)


_STAGES = frozenset(
    """
source-start source-ready plan-ready bootstrap-busy sandbox-build-failed sandbox-ready
repair-docker-service repair-docker-image retry-fresh-sandbox sandbox-qualified
retry-dependency-download packages-failed packages-ready weights-budget host-start
host-apply-failed host-ready
""".split()
)


class _Progress:
    """Persist only bounded, typed bootstrap events. Never store provider output."""

    def __init__(self, path):
        self.path = path
        self.started = time.monotonic()
        self.downloaded = self.reused = self.expected = 0

    def emit(self, stage, **metrics):
        row = dict(
            stage=stage,
            at_unix=time.time(),
            elapsed_s=round(time.monotonic() - self.started, 3),
            **metrics,
        )
        with self.path.open("a", encoding="utf-8") as stream:
            print(json.dumps(row), file=stream)

    def consume(self, raw):
        line = raw.decode("utf-8", "replace").strip()
        if line in _STAGES:
            self.emit(line)
            return
        if line.startswith("{"):
            try:
                phase = json.loads(line).get("stage")
            except (ValueError, RecursionError):
                return
            if phase in (
                "readonly",
                "writable",
                "cleanup",
                "docker_run",
                "docker_ps",
                "docker_rm",
                "docker_exec",
                "sandbox",
            ):
                self.emit("sandbox-failed-" + phase)
            return
        match = re.fullmatch(
            r"weights-(start|progress|verified|chunk) ([0-9]{1,14})(?: ([0-9]{1,14}))?",
            line,
        )
        if not match:
            return
        kind, n, m = match.groups()
        amount = int(n)
        extra = {}
        if kind == "start":
            self.expected = amount
        elif kind == "chunk":
            self.downloaded += amount
            extra["curl_code"] = int(m or 0)
        elif kind == "verified":
            self.reused += int(m or 0)
        self.emit(
            "weights-" + kind,
            expected_bytes=self.expected,
            downloaded_bytes=self.downloaded + (amount if kind == "progress" else 0),
            reused_bytes=self.reused,
            **extra,
        )


def _check_active(stop, end):
    _require(not stop.exists(), "bootstrap_stopped")
    _require(time.time() < end, "bootstrap_deadline")


def _stream(process, progress, stop, end):
    pending = b""
    heartbeat = time.monotonic() + 15
    while True:
        _check_active(stop, end)
        if time.monotonic() >= heartbeat:
            progress.emit("bootstrap-heartbeat")
            heartbeat = time.monotonic() + 15
        if not select.select([process.stdout], [], [], 1)[0]:
            continue
        chunk = os.read(process.stdout.fileno(), 65536)
        if not chunk:
            if pending:
                progress.consume(pending)
            break
        *lines, pending = (pending + chunk).split(b"\n")
        for line in lines:
            if len(line) <= 512:
                progress.consume(line)
        if len(pending) > 512:
            pending = b"!" * 513
    while process.poll() is None:
        _check_active(stop, end)
        time.sleep(0.25)
    progress.emit("bootstrap-exit", returncode=process.returncode)
    if process.returncode == 255:
        from .gemma_supervision import Recoverable

        raise Recoverable("ssh_lost")
    _require(process.returncode == 0, "bootstrap_failed")


STAGING_FILES = [
    "uv",
    "academy.pack",
    "academy.commit",
    "core.pack",
    "core.commit",
    "weights.json",
    "Dockerfile",
    "bootstrap.sh",
]


class LocalGuard:
    """Survives controller process loss. Requires the WSL host to remain online."""

    def __init__(self, rental, stage, *, run_root=None):
        self.rental = rental
        self.stage = operator_path(stage)
        self.run_root = (
            self.stage.parent if run_root is None else operator_path(run_root)
        )

    def __call__(self, action, assignment):
        if action == "close":
            close(self.rental, assignment)
            return {"closed": True}
        if action == "prepare":
            return {"host": self.prepare(assignment)}
        _require(action in {"check", "arm"})
        _require(
            (self.stage / "academy.commit").read_text().strip() == assignment["commit"]
        )
        if action == "check":
            subprocess.run(
                ["systemctl", "--user", "is-system-running"], check=True, timeout=10
            )
            with self.rental._service() as env:
                account = env.client._request("GET", "/api/v0/users/current/")
                _require(
                    account.get("billing_creditonly") == 1
                    and not account.get("autobill_amount")
                    and not account.get("autobill_threshold"),
                    "credit_only_required",
                )
            return {"scope": "local_process"}
        plan = bound(self.rental, assignment)
        digest = fingerprint(assignment)
        unit = "academy-nf4-" + digest[:24]
        path = self.run_root / (unit + ".json")
        worker._pin(path, assignment)
        seconds = math.floor(assignment["deadline_unix"] - time.time() - 175)
        _require(0 < seconds <= 3600)
        subprocess.run(
            [
                "systemd-run",
                "--user",
                "--collect",
                "--unit=" + unit,
                "--on-active=" + str(seconds) + "s",
                "--timer-property=AccuracySec=1s",
                "--property=UMask=0077",
                "--working-directory=" + str(CORE_ROOT),
                "--setenv=ENV_FILE=" + str(CORE_ROOT / ".env.dev"),
                "--setenv=PYTHONPATH="
                + os.pathsep.join(map(str, (MODULE_ROOT, CORE_ROOT))),
                sys.executable,
                "-m",
                __name__,
                str(path),
                digest,
            ],
            check=True,
            timeout=15,
        )
        subprocess.run(
            ["systemctl", "--user", "is-active", unit + ".timer"],
            check=True,
            timeout=10,
        )
        return {"timer": unit, "plan_id": plan.plan_id, "scope": "local_process"}

    def prepare(self, a):
        plan = bound(self.rental, a)
        end = a["deadline_unix"] - LOCAL_GUARD_CLOSE_SECONDS
        stop = self.run_root / "stop.json"
        progress = _Progress(self.run_root / (plan.plan_id + ".log"))
        progress.emit("ssh-wait")
        while True:
            _check_active(stop, end)
            with self.rental._service() as env:
                record = env.reconcile(plan.plan_id)
            _require(record.instance_id == a["instance_id"])
            self.rental._verify_running(plan, record)
            try:
                info = inspect(plan, record.instance, accept_new=True)
                break
            except VastError as error:
                if error.code not in {"vast.ssh_failed", "vast.direct_ssh_not_ready"}:
                    raise
                for _ in range(8):
                    _check_active(stop, end)
                    time.sleep(1)
        _require(info["facts"]["disk"]["free_bytes"] > 60000000000)
        digest = lease._known_hosts_digest(Path(plan.ssh_known_hosts))
        lease._check_trust(plan, record, digest)
        args = ssh_args(plan, record.instance)
        _check_active(stop, end)
        names = STAGING_FILES
        progress.emit(
            "upload-start",
            payload_bytes=sum((self.stage / n).stat().st_size for n in names),
        )
        # Lease-local lock before extraction prevents an interrupted SSH session
        # and a reconnect from overwriting one another's active bootstrap files.
        command = (
            "set -e; umask 077; mkdir -p /workspace/stage; cd /workspace/stage; "
            "exec 9>.bootstrap.lock; flock -n 9 || { echo bootstrap-busy; exit 1; }; "
            "tar xf -; "
        )
        command += " && ".join(
            "echo '" + worker.sha256(self.stage / n) + "  " + n + "' | sha256sum -c -"
            for n in names
        )
        command += " && exec bash bootstrap.sh"
        with subprocess.Popen(
            ["tar", "cf", "-", *names], cwd=self.stage, stdout=subprocess.PIPE
        ) as archive:
            try:
                with subprocess.Popen(
                    [*args, command],
                    stdin=archive.stdout,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                ) as process:
                    archive.stdout.close()
                    try:
                        _stream(process, progress, stop, end)
                    except BaseException:
                        process.kill()
                        raise
            except BaseException:
                archive.kill()
                progress.emit(
                    "bootstrap-stopped" if stop.exists() else "bootstrap-aborted"
                )
                raise
        _require(archive.returncode == 0, "bootstrap_upload_failed")
        return {
            "repo": "/workspace/academy",
            "python": "/workspace/data/remote-training/rpc-python",
            "root": "/workspace/data/remote-training",
            "sandbox_manifest": "/workspace/stage/cases.json",
            "known_hosts_sha256": digest,
        }


if __name__ == "__main__":
    watchdog(Path(sys.argv[1]), sys.argv[2])
