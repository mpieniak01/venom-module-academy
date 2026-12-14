"""Portable checksums for workers moved from the Venom host to Academy."""

from __future__ import annotations

import hashlib
from pathlib import Path

MODEL_SERVICES = Path(__file__).resolve().parent

# Every entry binds exact pairs of source bytes before and after the migration.
# Any subsequent edit is assigned its own real checksum.
_RELOCATED_SOURCES: dict[str, tuple[str, str]] = {
    "venom_core/services/functiongemma/cli.py": (
        "18084799ecc37b7107b5f67d38cca08ab5f06dd648d6931cd4e1c291c47b55f9",
        "bb5fbf6cf6983fa01bcace5e686a416f23f505922580d912207435fa51cea718",
    ),
    "venom_core/services/functiongemma/dataset.py": (
        "2cffa36cc184064869bb69cf3153ff0b7d5b5931c7812837e3163c8aca90bc73",
        "f7fdabbf63901fcf5102b118fe33a88a1a3356095ae9127bbf43b1a6c5c61d9d",
    ),
    "venom_core/services/functiongemma/encoding.py": (
        "ef19a0526211b20c20dcc31eaf1e84e06e0198ba172631a900620b32a10a96e8",
        "f145968c9dd7b44d75d68bfe52e71aa1a7eda7ae587f7e0278a445ed29c1d692",
    ),
    "venom_core/services/functiongemma/evaluation.py": (
        "192d497b96c68580b05fcb3282ca4ccc85aeebaf5d7a050729d8e0da0711c68f",
        "3b75783e7bc673c987c5f5f518a1160bf054816f0bebfc1f4891cbb25b3a77da",
    ),
    "venom_core/services/functiongemma/execution.py": (
        "9cb55eaee1aae7c21618df06a9a637b1182f3e38430546a0c289f83da8c5eb86",
        "1e3759df68186f3f6ea9470617e4b654ba38dbe37a462d220b2c49dae5b42291",
    ),
    "venom_core/services/functiongemma/profile.py": (
        "5ea5c9726ff7c2f33751719f418a0514e1cc92b32c19e9f35ed3403fe0955422",
        "a219f9b16c9c12424c99689c438092f616ccc8b0e2d5befdca02913553a84fa3",
    ),
    "venom_core/services/functiongemma/protocol.py": (
        "f206fc01d47ec552ed6d2b213758c5f5ee743ed356781d28b59eea006ad41c6b",
        "6b2dde841fe7d7e79b374c8ca8127801d164074fc708640ed4cae770386892cc",
    ),
    "venom_core/services/functiongemma/worker.py": (
        "4c6cb97e5f46bd7866b0e7436c958dfec7b6ae3be9982cf31abeb9aceae79755",
        "e304b36496e7da7a7442934af7d668449bb4b5e595d5c6490f162eaf56d241f2",
    ),
    "venom_core/services/gemma4_operator/cli.py": (
        "686abae2cc21a070316987ffbb1ab93e64b849c518ea7d1adad0493ee703b1ef",
        "64ed24cdce0c08158c3c0420a9679affb71813c6d51a2ec2f7bf18cb00f391e2",
    ),
    "venom_core/services/gemma4_operator/corpus.py": (
        "0b52877515fdf8c003cfcd4afcd46bbea8fabd130c81ec40b06d3556054d18a7",
        "611115d30c4a6ea85633545f653bc17c19b07362bba68f978930ad5dfcb69eed",
    ),
    "venom_core/services/gemma4_operator/evaluation.py": (
        "8ecac52fcb293a377ab9ef3e7352e93e55ff42478982bba47f996e9a8b633456",
        "a39d7cd28a41ea6381a0aa68c1c032164bdefd47f93d7c1a0199730ac6e598b2",
    ),
    "venom_core/services/gemma4_operator/material.py": (
        "522f97a5ddd3a3b756cd1593997da5998f497db37587164c18303a04d244e8d8",
        "b069ffb76b64239a6aee0e085fb59bf52f26ea06d6bc6bb14129d18f7abe8549",
    ),
    "venom_core/services/gemma4_operator/paths.py": (
        "54c80c2d3a3877fea831cc210a887a4c03842c70e3610d0fc089f6b95f0fcf0a",
        "1423c9cb43f6e29ff748343c677252d17e5a4de53e77cce41a12c1e335152672",
    ),
    "venom_core/services/gemma4_operator/preparation.py": (
        "6b30fa16fe5c4e15b422e90505942d5e566ec7676a09b816883e3ece09e348ef",
        "ba2031645fc129aeae70e7ce761f598170c341f0b38da77040fc2edd2bb709ca",
    ),
    "venom_core/services/gemma4_operator/protocol.py": (
        "b4986b3890f03c6769a53eca6ad78ad9f8d9d77469041507e88b2af845df25f0",
        "dfd9d1d3bc94f21615ec42eef80416c7e7a051bd9470b949d428d0808b68cc8c",
    ),
    "venom_core/services/gemma4_operator/retention.py": (
        "7954b937aa1798df1d12c261c514e0c2e9689e8c7c1338e64be73ce2ae392361",
        "9d37cda5f8b74d2ee13aa769aaf666908798e9961067502e5eb54025d4b2836d",
    ),
    "venom_core/services/gemma4_operator/runtime.py": (
        "14aa50cbd5de2c6a900bdf071d121b70cdef5a2be6c0abb34484743f438afe8b",
        "fee5bd009f62231e0a780fc8a23c018baa1c6aac41bbaa743d6d14840c388580",
    ),
    "venom_core/services/gemma4_operator/training.py": (
        "e63c4bfdeee1e6908a10586a32a31076fe5f171297add39ad11e752e49c14bf0",
        "946db34e99218c99517b5cf44f02f1ab29e238ea7feb1543c551af18b6797aec",
    ),
    "venom_core/services/gemma4_operator/training_worker.py": (
        "fc5b2b1ad76e2785040b7e04cf2a418d23ebe5a526772f86ca74102e6d2ea692",
        "4c9314f22da1f4173e7be744f012d8f6d035e361a513e90e0c1fdbe4bdf4e4fd",
    ),
    "venom_core/services/granite_operator/cli.py": (
        "da36e04f7af00686a4c8f64803cbf8ffe91847742f32ac4c299371c0f513065e",
        "50b5d1b0382ff6386519e4f19441719d0a41d2e331e9fa8940895d78a8877ac2",
    ),
    "venom_core/services/granite_operator/contract.py": (
        "cbd5a97d283bd09d90f59ce0704dd85b816d37cce301a599da50e9c4a494fb73",
        "becda5aa176d97941050d370a23c970177367cac894f5e2cf472b3a10b8f76b1",
    ),
    "venom_core/services/granite_operator/engine.py": (
        "3a4fc1fabd0a1d76fe87338b66a9387942f7159e789d6994a869c6723c258dbf",
        "3c82a550ee65e062a634c4abcec1f0bc49496253bf270bdeeac4aad8f6dbbca8",
    ),
}


def portable_source_name(path: Path) -> str:
    return f"venom_core/services/{path.parent.name}/{path.name}"


def portable_source_hash(path: Path) -> str:
    with path.open("rb") as stream:
        checksum = hashlib.file_digest(stream, "sha256").hexdigest()
    relocated = _RELOCATED_SOURCES.get(portable_source_name(path))
    if relocated is not None and checksum == relocated[0]:
        return relocated[1]
    return checksum
