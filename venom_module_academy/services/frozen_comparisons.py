"""Verification of frozen operator case manifests and fixtures."""

import json
import re
from pathlib import Path

from venom_module_academy.services.granite_operator.contract import file_digest, inside


def validate_case_images(case: dict, root: Path, files: dict) -> None:
    images = case.get("images", [])
    if not isinstance(images, list) or len(images) > 4:
        raise ValueError("comparison_case_images_invalid")
    for image in images:
        if not isinstance(image, dict) or set(image) != {"path", "sha256"}:
            raise ValueError("comparison_case_images_invalid")
        name, checksum = image["path"], image["sha256"]
        if (
            not isinstance(name, str)
            or name not in files
            or not isinstance(checksum, str)
            or re.fullmatch(r"[a-f\d]{64}", checksum, flags=re.ASCII) is None
            or files[name] != checksum
        ):
            raise ValueError("comparison_image_not_frozen")
        inside(root, name)


def load_frozen(manifest_path: Path) -> tuple[dict, list[dict]]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    root = manifest_path.parent.resolve()
    if manifest["cases"] not in manifest["files"]:
        raise ValueError("comparison_cases_not_in_manifest")
    for name, checksum in manifest["files"].items():
        if file_digest(inside(root, name)) != checksum:
            raise ValueError("comparison_dataset_changed:" + name)
    cases = [
        json.loads(line)
        for line in inside(root, manifest["cases"])
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    if len(cases) != manifest["case_count"] or len({c["id"] for c in cases}) != len(
        cases
    ):
        raise ValueError("comparison_cases_invalid")
    for case in cases:
        validate_case_images(case, root, manifest["files"])
        if not re.fullmatch(r"[a-z0-9_-]{1,80}", case["id"]):
            raise ValueError("comparison_case_id_invalid")
        folder = (root / case["fixture"]).resolve()
        if not folder.is_relative_to(root.resolve()) or not folder.is_dir():
            raise ValueError("comparison_fixture_invalid")
        paths = list(folder.rglob("*"))
        if any(path.is_symlink() for path in paths):
            raise ValueError("comparison_fixture_symlink")
        actual = {str(path.relative_to(root)) for path in paths if path.is_file()}
        prefix = str(folder.relative_to(root)) + "/"
        expected = {name for name in manifest["files"] if name.startswith(prefix)}
        if actual != expected:
            raise ValueError("comparison_fixture_inventory_changed")
    return manifest, cases
