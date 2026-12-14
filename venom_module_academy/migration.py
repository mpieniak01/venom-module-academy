"""Plan the Academy cutover and fingerprint the original state in place."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import stat
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, fields
from itertools import combinations
from pathlib import Path


class StateMigrationError(ValueError):
    """The proposed cutover cannot safely keep the existing state in place."""


_PATH_SETTINGS = {
    "ACADEMY_TRAINING_DIR",
    "ACADEMY_MODELS_DIR",
    "OMNI_NATIVE_TEXT_CATALOG_ROOT",
    "OMNI_NATIVE_TEXT_ARTIFACT_ROOT",
    "ACADEMY_USER_DATA_DIR",
    "ACADEMY_CONVERSION_OUTPUT_DIR",
    "STORAGE_PREFIX",
    "ENVIRONMENT_ROLE",
    "VENOM_RUNTIME_STATE_ROOT",
}
_JUDGE_AUDIT_FIELDS = {
    "VENOM_ACADEMY_JUDGE_AUDIT_ROOT": "judge_audit",
    "VENOM_ACADEMY_JUDGE_V4_AUDIT_ROOT": "judge_v4_audit",
    "VENOM_ACADEMY_JUDGE_V5_AUDIT_ROOT": "judge_v5_audit",
    "VENOM_ACADEMY_JUDGE_V6_AUDIT_ROOT": "judge_v6_audit",
}
_OPERATOR_PATHS = {
    "LOCAL_TRAINING_HOST_ROOT",
    "RESULT_REGISTRY_ROOT",
    "RESULT_QUARANTINE_ROOT",
}
# The operator's local host, registry, and quarantine are configured by explicit
# CLI arguments and can live below one another or in the training directory.
_NESTABLE = {
    "training": {
        "job_history",
        "active_adapter",
        "native_text_adapters",
        "user_data",
        "conversion_output",
        "local_training_host",
        "result_registry",
        "result_quarantine",
        "review_reservations",
        "vast_journal",
        *_JUDGE_AUDIT_FIELDS.values(),
    },
    "models": {"native_text_adapters", *_JUDGE_AUDIT_FIELDS.values()},
    "user_data": {"conversion_output"},
    "local_training_host": {"result_registry", "result_quarantine"},
}
_STATE_FILES = {"job_history", "active_adapter"}


def _absolute_path(repo_root: Path, value: str | Path) -> Path:
    raw = os.fspath(value)
    path = Path(raw)
    if (
        not raw
        or raw.startswith("~")
        or "\\" in raw
        or ":" in raw
        or ".." in path.parts
        or any(ord(char) < 32 or ord(char) == 127 for char in raw)
    ):
        raise StateMigrationError(f"unsafe state path: {raw!r}")
    # Collapse POSIX's special double-leading slash. Do not resolve symlinks.
    return Path("/") / (repo_root / path).as_posix().lstrip("/")


@dataclass(frozen=True)
class StatePaths:
    training: Path
    job_history: Path
    active_adapter: Path
    native_text_adapters: Path | None
    native_text_artifacts: Path | None
    user_data: Path
    conversion_output: Path
    self_learning: Path
    models: Path
    local_training_host: Path | None
    result_registry: Path | None
    result_quarantine: Path | None
    review_reservations: Path
    vast_journal: Path
    judge_audit: Path | None
    judge_v4_audit: Path | None
    judge_v5_audit: Path | None
    judge_v6_audit: Path | None

    @classmethod
    def from_settings(
        cls,
        repo_root: Path,
        values: Mapping[str, str] | None = None,
    ) -> StatePaths:
        """Map effective storage settings relative to the legacy host working directory."""
        repo_root = _absolute_path(Path.cwd(), repo_root)
        if len(repo_root.parts) < 3 or _inspect_path(repo_root, stat.S_ISDIR) is None:
            raise StateMigrationError(
                f"invalid repository working directory: {repo_root}"
            )
        settings = values or {}
        unknown = set(settings).difference(
            _PATH_SETTINGS, _OPERATOR_PATHS, _JUDGE_AUDIT_FIELDS
        )
        if unknown:
            raise StateMigrationError(
                f"unknown state settings: {', '.join(sorted(unknown))}"
            )

        role = settings.get("ENVIRONMENT_ROLE", "dev").strip().lower()
        if role not in {"dev", "preprod", "prod"}:
            raise StateMigrationError(f"unknown environment role: {role!r}")
        prefix = settings.get("STORAGE_PREFIX", "preprod" if role == "preprod" else "")
        state_suffix = prefix.strip("/")
        default_training = Path("data/training") / state_suffix

        def configured(name: str, default: Path) -> Path:
            return _absolute_path(repo_root, settings.get(name, default))

        def operator_path(name: str) -> Path | None:
            value = settings.get(name)
            return _absolute_path(repo_root, value) if value is not None else None

        runtime_override = settings.get("VENOM_RUNTIME_STATE_ROOT", "")
        runtime_root = _runtime_state_path(repo_root, role, prefix, runtime_override)
        audits = {
            field: _audit_path(repo_root, settings.get(name, ""))
            for name, field in _JUDGE_AUDIT_FIELDS.items()
        }
        native_text_root = settings.get("OMNI_NATIVE_TEXT_CATALOG_ROOT", "").strip()
        artifact_root = settings.get("OMNI_NATIVE_TEXT_ARTIFACT_ROOT", "").strip()
        paths = cls(
            training=configured("ACADEMY_TRAINING_DIR", default_training),
            job_history=repo_root / "data/training/jobs.jsonl",
            active_adapter=repo_root / "data/training/active_adapter.json",
            native_text_adapters=(
                _absolute_path(repo_root, native_text_root) / "adapters"
                if native_text_root
                else None
            ),
            native_text_artifacts=(
                _absolute_path(repo_root, artifact_root) if artifact_root else None
            ),
            user_data=configured(
                "ACADEMY_USER_DATA_DIR", default_training / "user_data"
            ),
            conversion_output=configured(
                "ACADEMY_CONVERSION_OUTPUT_DIR",
                default_training / "user_data/_converted_pool",
            ),
            self_learning=_absolute_path(
                repo_root, Path(prefix) / "data/academy/self_learning"
            ),
            models=configured("ACADEMY_MODELS_DIR", Path("data/models") / state_suffix),
            local_training_host=operator_path("LOCAL_TRAINING_HOST_ROOT"),
            result_registry=operator_path("RESULT_REGISTRY_ROOT"),
            result_quarantine=operator_path("RESULT_QUARANTINE_ROOT"),
            review_reservations=runtime_root / "openrouter/academy-review-reservations",
            vast_journal=runtime_root / "vast",
            **audits,
        )
        for path in paths.locations().values():
            if path is not None and (
                repo_root.is_relative_to(path) or path == repo_root / "data"
            ):
                raise StateMigrationError(f"state path is too broad: {path}")
        return paths

    def locations(self) -> dict[str, Path | None]:
        return {field.name: getattr(self, field.name) for field in fields(self)}


def _runtime_state_path(repo_root: Path, role: str, prefix: str, override: str) -> Path:
    historical = repo_root / ".venom_runtime"
    if override:
        selected = _absolute_path(repo_root, override)
        if role != "dev" and historical.is_relative_to(selected):
            raise StateMigrationError(
                f"runtime state overlaps the development root: {selected}"
            )
        return selected
    if role == "dev":
        return historical
    namespace = prefix.strip() or role
    if not all(char.isalnum() or char in "-_" for char in namespace):
        raise StateMigrationError(f"invalid runtime state namespace: {namespace!r}")
    return historical / namespace


def _audit_path(repo_root: Path, value: str) -> Path | None:
    if not value.strip():
        return None
    if not Path(value.strip()).is_absolute():
        raise StateMigrationError(f"judge audit root must be absolute: {value!r}")
    return _absolute_path(repo_root, value.strip())


def _inspect_path(
    path: Path, expected_type: Callable[[int], bool]
) -> os.stat_result | None:
    for parent in reversed(path.parents):
        try:
            if not stat.S_ISDIR(parent.lstat().st_mode):
                raise StateMigrationError(f"unsafe state path component: {parent}")
        except FileNotFoundError:
            return None
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not expected_type(info.st_mode):
        raise StateMigrationError(f"unexpected state path type: {path}")
    return info


def _check_path_collisions(locations: Mapping[str, Path | None]) -> None:
    # The checkpoint boundary may contain several already managed locations.
    entries = [
        (name, path)
        for name, path in locations.items()
        if path is not None and name != "native_text_artifacts"
    ]
    for (name, path), (other_name, other_path) in combinations(entries, 2):
        if (
            path == other_path
            or (
                other_path.is_relative_to(path)
                and other_name not in _NESTABLE.get(name, ())
            )
            or (
                path.is_relative_to(other_path)
                and name not in _NESTABLE.get(other_name, ())
            )
        ):
            raise StateMigrationError(
                f"state path collision: {name} ({path}) and {other_name} ({other_path})"
            )


def _checksum(path: Path, expected: os.stat_result) -> dict[str, str | int]:
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(path, flags), "rb") as stream:
        if _fingerprint(os.fstat(stream.fileno())) != _fingerprint(expected):
            raise StateMigrationError(f"state changed during fingerprinting: {path}")
        os.set_blocking(stream.fileno(), True)
        sha256 = hashlib.file_digest(stream, "sha256").hexdigest()
        if _fingerprint(os.fstat(stream.fileno())) != _fingerprint(expected):
            raise StateMigrationError(f"state changed during fingerprinting: {path}")
    if _fingerprint(path.lstat()) != _fingerprint(expected):
        raise StateMigrationError(f"state changed during fingerprinting: {path}")
    return {"size": expected.st_size, "sha256": sha256}


def _fingerprint(info: os.stat_result) -> tuple[int, ...]:
    return (
        info.st_dev,
        info.st_ino,
        info.st_mode,
        info.st_size,
        info.st_mtime_ns,
        info.st_ctime_ns,
    )


def _inventory(path: Path, inventory: dict[str, dict[str, str | int]]) -> None:
    info = path.lstat()
    if stat.S_ISDIR(info.st_mode):
        for child in sorted(path.iterdir()):
            _inventory(child, inventory)
        if _fingerprint(path.lstat()) != _fingerprint(info):
            raise StateMigrationError(f"state changed during fingerprinting: {path}")
    elif stat.S_ISREG(info.st_mode):
        inventory[str(path)] = _checksum(path, info)
    elif stat.S_ISLNK(info.st_mode):
        target = os.fsencode(os.readlink(path))
        if _fingerprint(path.lstat()) != _fingerprint(info):
            raise StateMigrationError(f"state changed during fingerprinting: {path}")
        inventory[str(path)] = {
            "kind": "symlink",
            "size": len(target),
            "sha256": hashlib.sha256(target).hexdigest(),
        }
    else:
        raise StateMigrationError(f"unsafe state inventory entry: {path}")


def plan_state_migration(
    legacy: StatePaths,
    module: StatePaths | None = None,
    *,
    checksums: bool = False,
) -> dict:
    """Compare locations and optionally hash the original state while writes are paused."""
    source = legacy.locations()
    target = (legacy if module is None else module).locations()
    for locations in (source, target):
        _check_path_collisions(locations)

    for name, old_path in source.items():
        new_path = target[name]
        if old_path != new_path:
            raise StateMigrationError(
                f"in-place cutover requires matching locations for {name}: "
                f"{old_path} -> {new_path}"
            )

    mapping = {}
    existing = {}
    seen = {}
    for name, path in source.items():
        if path is not None:
            if (
                not path.is_absolute()
                or len(path.parts) < 3
                or path != _absolute_path(Path.cwd(), path)
            ):
                raise StateMigrationError(f"unsafe state path: {path}")
            kind = stat.S_ISREG if name in _STATE_FILES else stat.S_ISDIR
            info = _inspect_path(path, kind)
            if info is not None:
                identity = (info.st_dev, info.st_ino)
                if identity in seen and not (
                    seen[identity] == path
                    and (
                        name == "native_text_artifacts"
                        or existing.get("native_text_artifacts") == path
                    )
                ):
                    raise StateMigrationError(
                        f"aliased state paths: {seen[identity]} and {path}"
                    )
                seen[identity] = path
                existing[name] = path
        mapping[name] = {
            "source": str(path) if path is not None else None,
            "target": str(path) if path is not None else None,
            "present": name in existing,
        }

    inventory = None
    if checksums:
        inventory = {}
        roots = set(existing.values())
        for path in sorted(roots, key=lambda item: (len(item.parts), item)):
            if not any(parent in roots for parent in path.parents):
                _inventory(path, inventory)
    return {
        "dry_run": True,
        "operations": [],
        "paths": mapping,
        "checksums": inventory,
    }


def _parse_overrides(arguments: Sequence[str]) -> dict[str, str]:
    result = {}
    for argument in arguments:
        name, separator, value = argument.partition("=")
        if not separator or not name or name in result:
            raise StateMigrationError(
                f"expected a unique NAME=PATH setting: {argument!r}"
            )
        result[name] = value
    return result


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repo-root", type=Path, required=True, help="Legacy Venom working directory"
    )
    parser.add_argument("--setting", metavar="NAME=PATH", action="append", default=[])
    parser.add_argument("--module-repo-root", type=Path)
    parser.add_argument(
        "--module-setting", metavar="NAME=PATH", action="append", default=[]
    )
    parser.add_argument(
        "--checksums",
        action="store_true",
        help="Read and hash the original files in place while writes are paused",
    )
    args = parser.parse_args(argv)
    try:
        values = _parse_overrides(args.setting)
        overrides = _parse_overrides(args.module_setting)
        legacy = StatePaths.from_settings(args.repo_root, values)
        module = StatePaths.from_settings(
            args.module_repo_root or args.repo_root, values | overrides
        )
        report = plan_state_migration(legacy, module, checksums=args.checksums)
    except (OSError, StateMigrationError) as error:
        parser.exit(2, f"{parser.prog}: {error}\n")
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
