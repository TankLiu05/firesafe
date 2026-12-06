from fastapi import APIRouter
from sqlalchemy import text

from config import settings
from database import SessionLocal
from schemas import HealthComponent, HealthResponse
from services.storage import storage_service


router = APIRouter(tags=["系统"])


@router.get("/health", response_model=HealthResponse, summary="检查后端基础服务状态")
def health_check() -> HealthResponse:
    database = HealthComponent(status="unavailable")
    object_storage = HealthComponent(status="unavailable")

    try:
        with SessionLocal() as session:
            session.execute(text("SELECT 1"))
        database = HealthComponent(status="ok")
    except Exception as exc:
        database.detail = str(exc)

    try:
        storage_service.ensure_bucket()
        object_storage = HealthComponent(status="ok")
    except Exception as exc:
        object_storage.detail = str(exc)

    overall = "ok" if database.status == "ok" and object_storage.status == "ok" else "degraded"
    return HealthResponse(
        status=overall,
        service=settings.app_name,
        version=settings.app_version,
        database=database,
        object_storage=object_storage,
    )
