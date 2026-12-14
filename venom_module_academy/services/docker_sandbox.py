"""Bounded Docker workspaces for native training evaluation."""

from __future__ import annotations

import re
import shutil
import stat
import subprocess
import tarfile
import tempfile
import time
import uuid
from pathlib import Path, PurePosixPath


MAX_WORKSPACE_BYTES = 16 * 1024 * 1024
MAX_WORKSPACE_ENTRIES = 1024
MAX_FILE_BYTES = 1024 * 1024
MAX_ARCHIVE_BYTES = 20 * 1024 * 1024


class WorkspaceLimitError(ValueError):
    """An isolated task exceeded its bounded workspace/export budget."""


def workspace_entries(root: Path) -> list[Path]:
    """Bound file count and logical sizes before hashing any task-controlled data."""
    result: list[Path] = []
    total = 0
    for path in root.rglob("*"):
        if len(result) >= MAX_WORKSPACE_ENTRIES:
            raise WorkspaceLimitError("comparison_workspace_entries")
        info = path.lstat()
        if stat.S_ISREG(info.st_mode):
            total += info.st_size
            if info.st_size > MAX_FILE_BYTES or total > MAX_WORKSPACE_BYTES:
                raise WorkspaceLimitError("comparison_workspace_bytes")
        elif not (stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode)):
            raise WorkspaceLimitError("comparison_workspace_special_file")
        result.append(path)
    return result


def restore_workspace(archive_file, workspace: Path) -> None:
    """Validate a bounded Docker export before replacing an owned task directory."""
    if archive_file.tell() > MAX_ARCHIVE_BYTES:
        raise WorkspaceLimitError("comparison_workspace_archive")
    archive_file.seek(0)
    with tarfile.open(fileobj=archive_file, mode="r:", encoding="utf-8") as archive:
        members = archive.getmembers()
        if len(members) > MAX_WORKSPACE_ENTRIES + 1:
            raise WorkspaceLimitError("comparison_workspace_entries")
        total = 0
        for member in members:
            name = PurePosixPath(member.name)
            if (
                name.is_absolute()
                or ".." in name.parts
                or not (member.isfile() or member.isdir())
            ):
                raise WorkspaceLimitError("comparison_workspace_unsafe_archive")
            if member.isfile():
                total += member.size
                if member.size > MAX_FILE_BYTES or total > MAX_WORKSPACE_BYTES:
                    raise WorkspaceLimitError("comparison_workspace_bytes")
        with tempfile.TemporaryDirectory(
            prefix="g01-export-", dir=workspace.parent
        ) as directory:
            staging = Path(directory)
            archive.extractall(staging, members=members, filter="data")
            entries = workspace_entries(staging)
            # The data filter omits directory modes; a restrictive host umask
            # would make the exported tree unreadable to the sandbox UID.
            for path in entries:
                if path.is_dir():
                    path.chmod(0o755)
            # The model can only write its tmpfs. This is the owned host copy.
            for path in workspace.iterdir():
                if path.is_dir() and not path.is_symlink():
                    shutil.rmtree(path)
                else:
                    path.unlink()
            for path in staging.iterdir():
                shutil.move(str(path), str(workspace / path.name))


class DockerTool:
    """Only a new task directory is mounted. No network, GPU or host socket."""

    def __init__(self, workspace: Path, image: str, run_id: str, *, readonly=False):
        if not re.fullmatch(r"sha256:[a-f0-9]{64}", image):
            raise ValueError("comparison_image_not_pinned")
        if not re.fullmatch(r"[a-f0-9]{32}", run_id):
            raise ValueError("comparison_run_id_invalid")
        self.workspace = workspace.resolve(strict=True)
        workspace_entries(self.workspace)
        self.readonly = readonly
        path = str(self.workspace)
        if "," in path or "\n" in path:
            raise ValueError("comparison_mount_path_invalid")
        self.name = "g01-eval-" + run_id[:12] + "-" + uuid.uuid4().hex[:12]
        self.closed = False
        destination = "/workspace" if readonly else "/seed"
        mount = "type=bind,source=" + path + ",destination=" + destination + ",readonly"
        command = [
            "docker",
            "run",
            "--detach",
            "--pull=never",
            "--name",
            self.name,
            "--label",
            "venom.g01_comparison_run=" + run_id,
            "--network",
            "none",
            "--read-only",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--pids-limit",
            "64",
            "--memory",
            "1g",
            "--cpus",
            "2",
            "--user",
            "1000:1001",
            "--tmpfs",
            "/tmp:rw,noexec,nosuid,size=128m,mode=1777",
            "--env",
            "HOME=/tmp",
            "--env",
            "PYTHONDONTWRITEBYTECODE=1",
            "--env",
            "PYTEST_ADDOPTS=-p no:cacheprovider --noconftest -o addopts= -o filterwarnings=",
            "--mount",
            mount,
            "--workdir",
            "/workspace",
            "--entrypoint",
            "/bin/sleep",
            image,
            "infinity",
        ]
        if readonly:
            # A root-operated VM exports fixtures owned by root. Trust only this
            # isolated, read-only mount; never change host or wildcard Git trust.
            command[2:2] = [
                "--env",
                "GIT_CONFIG_COUNT=1",
                "--env",
                "GIT_CONFIG_KEY_0=safe.directory",
                "--env",
                "GIT_CONFIG_VALUE_0=/workspace",
            ]
        if not readonly:
            command[2:2] = [
                "--tmpfs",
                "/workspace:rw,exec,nosuid,nodev,size=16m,nr_inodes=1024,uid=1000,gid=1001,mode=0700",
            ]
        subprocess.run(command, capture_output=True, check=True, timeout=20)
        if not readonly:
            try:
                subprocess.run(
                    ["docker", "exec", self.name, "cp", "-a", "/seed/.", "/workspace/"],
                    capture_output=True,
                    check=True,
                    timeout=20,
                )
            except BaseException:
                self.close()
                raise

    def _sync(self) -> None:
        if self.readonly:
            return
        with tempfile.TemporaryFile() as archive, tempfile.TemporaryFile() as stderr:
            try:
                result = subprocess.run(
                    [
                        "prlimit",
                        f"--fsize={MAX_ARCHIVE_BYTES}:{MAX_ARCHIVE_BYTES}",
                        "--",
                        "docker",
                        "exec",
                        self.name,
                        "tar",
                        "-C",
                        "/workspace",
                        "-cf",
                        "-",
                        ".",
                    ],
                    stdout=archive,
                    stderr=stderr,
                    timeout=8,
                    check=False,
                )
            except subprocess.TimeoutExpired as error:
                raise WorkspaceLimitError(
                    "comparison_workspace_export_timeout"
                ) from error
            if result.returncode:
                raise WorkspaceLimitError("comparison_workspace_export_failed")
            try:
                restore_workspace(archive, self.workspace)
            except (tarfile.TarError, OSError) as error:
                raise WorkspaceLimitError(
                    "comparison_workspace_export_invalid"
                ) from error

    def execute(self, command: str, timeout: int = 8) -> dict:
        if self.closed:
            raise RuntimeError("comparison_container_closed")
        start = time.monotonic()
        timed_out = False
        with tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
            try:
                result = subprocess.run(
                    [
                        "prlimit",
                        "--fsize=1048576:1048576",
                        "--",
                        "docker",
                        "exec",
                        self.name,
                        "timeout",
                        "-k",
                        "1",
                        str(timeout),
                        "bash",
                        "--noprofile",
                        "--norc",
                        "-c",
                        'ulimit -f 1024; exec bash --noprofile --norc -c "$1"',
                        "limited-tool",
                        command,
                    ],
                    stdout=stdout,
                    stderr=stderr,
                    timeout=timeout + 3,
                    check=False,
                )
                code = result.returncode
                timed_out = code == 124 or (
                    code == 137 and time.monotonic() - start >= timeout
                )
            except subprocess.TimeoutExpired:
                code = None
                timed_out = True
            sizes = [stream.tell() for stream in (stdout, stderr)]
            truncated = any(size >= 1_048_576 for size in sizes)
            outputs = []
            for stream in (stdout, stderr):
                stream.seek(0)
                outputs.append(stream.read(16_384).decode(errors="replace"))
            workspace_error = None
            try:
                self._sync()
            except WorkspaceLimitError as error:
                workspace_error = str(error)
            if truncated or timed_out or code == 137 or workspace_error:
                self.close()
        return {
            "stdout": outputs[0],
            "stderr": outputs[1],
            "exit_code": code,
            "output_truncated": truncated or any(size > 16_384 for size in sizes),
            "execution_timed_out": timed_out,
            "execution_killed": code == 137,
            "workspace_error": workspace_error,
            "seconds": time.monotonic() - start,
        }

    def close(self):
        if not self.closed:
            subprocess.run(
                ["docker", "rm", "--force", self.name],
                capture_output=True,
                check=True,
                timeout=15,
            )
            self.closed = True


def cleanup_owned(run_id: str) -> bool:
    result = subprocess.run(
        [
            "docker",
            "ps",
            "--all",
            "--quiet",
            "--filter",
            "label=venom.g01_comparison_run=" + run_id,
        ],
        capture_output=True,
        text=True,
        check=True,
        timeout=15,
    )
    ids = result.stdout.split()
    if ids:
        subprocess.run(
            ["docker", "rm", "--force", *ids],
            capture_output=True,
            check=True,
            timeout=20,
        )
    remaining = subprocess.run(
        [
            "docker",
            "ps",
            "--all",
            "--quiet",
            "--filter",
            "label=venom.g01_comparison_run=" + run_id,
        ],
        capture_output=True,
        text=True,
        check=True,
        timeout=15,
    )
    return not remaining.stdout.strip()
