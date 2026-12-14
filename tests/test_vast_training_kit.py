"""Cover the source-distributed Vast training kit through Academy CI."""

import importlib.util
from pathlib import Path

kit_tests = (
    Path(__file__).resolve().parents[1] / "scripts" / "vast_training" / "test_kit.py"
)
spec = importlib.util.spec_from_file_location(
    "academy_vast_training_kit_tests", kit_tests
)
assert spec is not None and spec.loader is not None
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
TestVastTrainingKit = module.KitTests
