"""Stable evidence digests for the reviewed PR2 package relocation."""

import hashlib
from pathlib import Path

from venom_core.utils.operator_files import digest
from venom_module_academy.services.layout import MODULE_ROOT

# Bind the byte-exact source after relocation to its reviewed Venom ab68ac33 digest.
# The reviewed relocation changes imports, locators, and this digest lookup.
# Any additional code change uses its actual digest and requires requalification.
_RELOCATED = {
    "local_semantic_judge.py": (
        "e537fdc785ad5dc64c45035ba573e4f0401db8cdc367daa2fe8c520dac008e0e",
        "d443e9fcf81e86470f50bab75389621bbee15b5d920153afb58f49d78543a4d0",
    ),
    "openrouter_judge_transport.py": (
        "f66b7f22502e2f01978b74364f35d8d5bdb748c8fce75e87a3d9857cef14f3bd",
        "f32f63bb73ed0131c26ca0ee9423c48b18ef07643088cc8f0663631ebc385c51",
    ),
    "openrouter_semantic_judge.py": (
        "06c223392c97b3a3d5c5c3a7cb7076a053cb56c9a5e507869f94aa7a9ce8501a",
        "95a3ccde72a4c72abf0e970d9e1a205157334896dbab3f43c87f54255827f523",
    ),
    "profiles.py": (
        "7e197816bda80161d30f205e9604bc8fc3e397be0515361530e57ca301592a1b",
        "c74df0c3e2c1eae7f3809855410637250300fd05adc27e96d2d2cd855efbff92",
    ),
    "semantic_judge_audit.py": (
        "5d598824698ced02c38fb6861503583c86f33426172183654169d1a25d15e8ec",
        "d2f52c06b30b25c6ebfb4b77c4e2d9a9c1ed8ce17774865b7c6eac27f2abd964",
    ),
    "semantic_judge_v4.py": (
        "8a1ee4cd3be4353807982c00331e6f1861056071acd403502157289c8305ccf1",
        "0826df05e7bd8e6d5bee8ae9311919e8e59f7d1968ae4b3b58b34c053051b3e2",
    ),
    "semantic_openrouter_audit.py": (
        "b179c6dbb5389b330f13604feb4e2d574afd4ab4e97aef54c08842599d7251f9",
        "3b1b87fd533e3fea44ddecaea030219d9920e96e775585d3dd0f067a3df2df1c",
    ),
    "semantic_openrouter_targeted.py": (
        "84b11c7e2ec5f8fb009bf708d42bc5d43c6f954c91c2fd645980143beeb922a8",
        "a9e632ce373297d3b31da2ad8e080ff21f70133aeba3793eee74a90af750e0d7",
    ),
}


def implementation_digest(path: Path) -> str:
    """Retain existing qualification only for the exact audited relocation."""
    if path.is_relative_to(MODULE_ROOT):
        # Installed sources can live in a .codex worktree. Only trust regular
        # files at canonical paths inside this package, never arbitrary inputs.
        if path.resolve(strict=True) != path or not path.is_file():
            raise ValueError("academy_worker_source_path_invalid")
        with path.open("rb") as stream:
            actual = hashlib.file_digest(stream, "sha256").hexdigest()
    else:
        actual = digest(path)
    relocated = _RELOCATED.get(path.name)
    if relocated is not None and actual == relocated[0]:
        return relocated[1]
    return actual
