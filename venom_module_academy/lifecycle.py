"""Lifecycle and host dependencies for one Academy controller per process."""

import asyncio
import logging
from collections.abc import Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastapi import FastAPI

from venom_module_academy.api.routes import (
    academy,
    academy_models,
    academy_self_learning,
)
from venom_module_academy.services.academy.dataset_curator import DatasetCurator
from venom_module_academy.services.academy.gpu_habitat import GPUHabitat
from venom_module_academy.services.academy.professor import Professor
from venom_module_academy.services.academy.self_learning_service import (
    SelfLearningService,
)
from venom_module_academy.services.layout import CORE_ROOT
from venom_module_academy.services.training_experiments.operator import (
    create_campaign_operator_provider,
)

logger = logging.getLogger(__name__)
_owner: FastAPI | None = None


@dataclass(frozen=True)
class AcademyHostContext:
    """Services supplied by the Venom host after its startup."""

    settings: Any
    lessons_store: Any
    vector_store: Any
    model_manager: Any
    get_kernel: Callable[[], Any]


@dataclass(frozen=True)
class AcademyServices:
    professor: Professor
    curator: DatasetCurator
    habitat: GPUHabitat
    self_learning: SelfLearningService


def _close_habitat(habitat: GPUHabitat) -> None:
    if habitat.client is not None:
        habitat.client.close()


def _build_services(context: AcademyHostContext, kernel: Any) -> AcademyServices:
    curator = DatasetCurator(lessons_store=context.lessons_store)
    habitat = GPUHabitat(enable_gpu=context.settings.ACADEMY_ENABLE_GPU)
    try:
        professor = Professor(
            kernel=kernel,
            dataset_curator=curator,
            gpu_habitat=habitat,
            lessons_store=context.lessons_store,
        )
        self_learning = SelfLearningService(
            storage_dir=str(
                Path(context.settings.STORAGE_PREFIX) / "data/academy/self_learning"
            ),
            repo_root=str(CORE_ROOT),
            vector_store=context.vector_store,
            gpu_habitat=habitat,
            model_manager=context.model_manager,
            trainable_models_loader=academy_models.list_trainable_models,
            is_model_trainable_fn=academy_models.is_model_trainable,
        )
    except Exception:
        _close_habitat(habitat)
        raise
    return AcademyServices(professor, curator, habitat, self_learning)


def _status(app: FastAPI, state: str, reason_code: str) -> None:
    for record in getattr(app.state, "optional_module_diagnostics", ()):
        if record["module_id"] == "academy" and record.get("module_root"):
            record.update(state=state, reason_code=reason_code)
            return


def _discard_unpublished_services(task: asyncio.Task[AcademyServices]) -> None:
    if not task.cancelled() and task.exception() is None:
        _close_habitat(task.result().habitat)


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _owner
    providers = getattr(app.state, "operator_task_providers", None)
    if _owner is not None or (providers is not None and "academy" in providers):
        raise RuntimeError("The host already has an Academy controller")
    _owner = app
    _status(app, "initializing", "academy_initializing")
    build: asyncio.Task[AcademyServices] | None = None
    services: AcademyServices | None = None
    provider = None

    async def initialize():
        nonlocal build, services, provider, providers
        try:
            context = app.state.academy_host_context
            kernel = context.get_kernel()
            if kernel is None:
                await asyncio.sleep(0.25)
                kernel = context.get_kernel()
            if kernel is None:
                raise RuntimeError("Venom kernel unavailable")
            build = asyncio.create_task(
                asyncio.to_thread(_build_services, context, kernel)
            )
            services = await asyncio.shield(build)
            academy.set_dependencies(
                professor=services.professor,
                dataset_curator=services.curator,
                gpu_habitat=services.habitat,
                lessons_store=context.lessons_store,
                model_manager=context.model_manager,
            )
            academy_self_learning.set_dependencies(
                self_learning_service=services.self_learning
            )
            provider = create_campaign_operator_provider()
            providers = getattr(app.state, "operator_task_providers", None)
            if providers is None:
                app.state.operator_task_providers = providers = {}
            providers["academy"] = provider
            _status(app, "loaded", "academy_ready")
        except Exception:
            logger.exception("Academy initialization failed")
            _status(app, "unavailable", "module_initialization_failed")

    startup = asyncio.create_task(initialize())
    try:
        yield
    finally:
        try:
            startup.cancel()
            await asyncio.gather(startup, return_exceptions=True)
            if provider is not None and providers.get("academy") is provider:
                providers.pop("academy")
            if services is not None:
                academy_self_learning.set_dependencies()
                academy.set_dependencies()
                try:
                    await services.self_learning.shutdown()
                finally:
                    _close_habitat(services.habitat)
            elif build is not None:
                build.add_done_callback(_discard_unpublished_services)
        finally:
            _owner = None
