import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from config import settings
from routers import buildings, conversion, health, plans, simulation
from services.db_init import ensure_database_schema
from services.storage import storage_service


logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI):
    try:
        await asyncio.to_thread(ensure_database_schema)
    except Exception as exc:
        logger.warning("数据库结构自检未完成，请确认 MySQL 已启动：%s", exc)
    try:
        await asyncio.to_thread(storage_service.ensure_bucket)
    except Exception as exc:
        logger.warning("MinIO 暂不可用，服务将以降级状态启动：%s", exc)
    yield


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="FireSafe 建筑图纸与三维模型文件管理接口",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health.router, prefix=settings.api_prefix)
app.include_router(buildings.router, prefix=settings.api_prefix)
app.include_router(plans.router, prefix=settings.api_prefix)
app.include_router(conversion.router, prefix=settings.api_prefix)
app.include_router(simulation.router, prefix=settings.api_prefix)


@app.get("/", include_in_schema=False)
def root() -> dict[str, str]:
    return {"service": settings.app_name, "docs": "/docs", "health": f"{settings.api_prefix}/health"}
