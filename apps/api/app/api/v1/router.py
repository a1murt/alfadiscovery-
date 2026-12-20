from fastapi import APIRouter

from .demo import router as demo_router
from .diseases import router as diseases_router
from .screens import router as screens_router
from .targets import router as targets_router

v1_router = APIRouter(prefix="/v1")
v1_router.include_router(targets_router, prefix="/targets", tags=["targets"])
v1_router.include_router(diseases_router, prefix="/diseases", tags=["diseases"])
v1_router.include_router(screens_router, prefix="/screens", tags=["screens"])
# ALFA DISCOVERY v1 interactive demo - read-only, preloaded dossiers only.
v1_router.include_router(demo_router, prefix="/demo", tags=["demo"])
# The same routes under the name the public page uses. Visitors see this prefix
# in the .xlsx link, and the site must not call itself a demo.
v1_router.include_router(demo_router, prefix="/discovery", tags=["discovery"])
