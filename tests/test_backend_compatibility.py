"""Protect persisted qualification and run state during the module transition."""

import asyncio
import hashlib

from venom_module_academy.services.academy.self_learning_service import (
    SelfLearningService,
)
from venom_module_academy.services.training_experiments import (
    openrouter_semantic_judge,
    semantic_judge_v4,
)
from venom_module_academy.services.training_experiments.implementation_identity import (
    implementation_digest,
)


def test_pre_extraction_qualification_identities_remain_valid(tmp_path):
    # These are observed values from Venom ab68ac33.
    assert (
        openrouter_semantic_judge.implementation_identity()
        == "313d8351f7fcb52942181f7a605c62cb9b8c609a4c4b36da434eb811b4ac57b2"
    )
    assert semantic_judge_v4.implementation_hashes(judge_id="semantic-local-v6") == {
        "audit_runner": "d2f52c06b30b25c6ebfb4b77c4e2d9a9c1ed8ce17774865b7c6eac27f2abd964",
        "judge": "d443e9fcf81e86470f50bab75389621bbee15b5d920153afb58f49d78543a4d0",
        "provenance": "6eff7dc8db6a8fe29098b27fdcca51c238936640149531dedf8bc7cefb68f2c9",
        "v4_verifier": "0826df05e7bd8e6d5bee8ae9311919e8e59f7d1968ae4b3b58b34c053051b3e2",
        "v5": "5242dc7727be81337fd85277519fb2f5fa3c8958e0944cd78246c961a310889a",
        "v6": "86df2200aa2d10c21e0b6cdd99749a6cee416396bf5f687663a6d75ce0f4de2f",
    }

    changed = tmp_path / "openrouter_semantic_judge.py"
    changed.write_text("# A changed source needs a new qualification.\n")
    assert (
        implementation_digest(changed)
        == hashlib.sha256(changed.read_bytes()).hexdigest()
    )


def test_shutdown_waits_for_own_tasks_and_preserves_state(tmp_path):
    marker = tmp_path / "training-history"
    marker.write_text("exists before shutdown")

    async def exercise_shutdown():
        service = SelfLearningService(storage_dir=str(tmp_path))
        pending = asyncio.create_task(asyncio.sleep(600))
        pending.add_done_callback(
            lambda _: service._clear_pipeline_task_reference("example")
        )
        service._pipeline_tasks["example"] = pending

        await service.shutdown()
        await service.shutdown()

        assert pending.cancelled()
        assert not service._pipeline_tasks

    asyncio.run(exercise_shutdown())
    assert marker.read_text() == "exists before shutdown"
