"""Academy API routes and module lifespan."""

from fastapi import APIRouter
from venom_module_academy.api.routes import (
    academy,
    academy_experiment_campaigns,
    academy_experiments,
    academy_self_learning,
)


def _lifespan(app):
    from venom_module_academy.lifecycle import lifespan

    return lifespan(app)


router = APIRouter(lifespan=_lifespan)
router.include_router(academy.router)
router.include_router(academy_experiments.router)
router.include_router(academy_experiment_campaigns.router)
router.include_router(academy_self_learning.router)
