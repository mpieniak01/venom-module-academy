"""Verify Academy model qualification and runtime compatibility."""

import pytest

from venom_module_academy.services.academy.trainable_catalog_service import (
    assess_runtime_base_model_compatibility,
    get_model_non_trainable_reason,
    resolve_runtime_compatibility,
)


@pytest.mark.parametrize("model", ["google/gemma-4-E4B-it", "google/gemma-4-12B-it"])
def test_both_native_models_require_remote_qualification_in_academy(model):
    reason = get_model_non_trainable_reason(model, "huggingface")
    assert "remote host qualification" in reason


@pytest.mark.parametrize("model", ["google/gemma-4-12B-it", "gemma-4-12b-it"])
def test_unqualified_gemma_is_not_local_academy_trainable(model):
    for metadata in (None, {"training_runtime": "huggingface"}):
        assert (
            get_model_non_trainable_reason(
                model, provider="huggingface", model_metadata=metadata
            )
            == "Gemma 4 12B training is deferred to remote host qualification"
        )


def test_existing_other_hf_models_keep_trainability_policy():
    assert (
        get_model_non_trainable_reason("google/gemma-3-4b-it", provider="huggingface")
        is None
    )


class TestRuntimeCompatibilityOnnx202D:
    def test_onnx_is_compatible_for_hf_provider(self) -> None:
        compat = resolve_runtime_compatibility(
            provider="huggingface",
            available_runtime_ids=["vllm", "ollama", "onnx"],
            model_id="google/gemma-3-4b-it",
        )
        assert compat.get("onnx") is True, (
            "202D: ONNX must be compatible for HuggingFace models (direct deploy supported)"
        )

    def test_onnx_is_compatible_for_unsloth_provider(self) -> None:
        compat = resolve_runtime_compatibility(
            provider="unsloth",
            available_runtime_ids=["vllm", "ollama", "onnx"],
            model_id="unsloth/Phi-3-mini-4k-instruct",
        )
        assert compat.get("onnx") is True, (
            "202D: ONNX must be compatible for unsloth provider models"
        )

    def test_onnx_artifact_stays_incompatible_with_ollama(self) -> None:
        """ONNX artifacts themselves are still inference-only, not LoRA-trainable."""
        compat = resolve_runtime_compatibility(
            provider="onnx",  # model IS an ONNX artifact
            available_runtime_ids=["vllm", "ollama", "onnx"],
            model_id="phi3.5-mini-instruct-onnx",
        )
        assert compat.get("ollama") is False


class TestP0CriteriaSatisfied:
    def test_onnx_runtime_compatibility_flag(self) -> None:
        """Verify onnx_runtime_compatibility_flag=True for Gemma-3 (P0 gate)."""
        assessment = assess_runtime_base_model_compatibility(
            base_model="google/gemma-3-4b-it",
            runtime_id="onnx",
            available_runtime_ids=["vllm", "ollama", "onnx"],
        )
        assert assessment["is_compatible"] is True, (
            "P0: onnx_runtime_compatibility_flag must be True for gemma-3-4b-it"
        )
