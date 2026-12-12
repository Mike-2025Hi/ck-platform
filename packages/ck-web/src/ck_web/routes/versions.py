from __future__ import annotations

from ck_web.versions import read_versions
from fastapi import APIRouter

router = APIRouter(prefix="/api", tags=["versions"])


@router.get("/versions")
def get_versions() -> dict:
    return read_versions()
