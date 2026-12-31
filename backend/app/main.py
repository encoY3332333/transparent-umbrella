"""应用入口：`uvicorn app.main:app --reload`。

启动流程刻意保持极简——建目录、配日志、挂路由。
**建表不在这里做**，交给 `alembic upgrade head`：否则开发期某次启动就会
悄悄给正式库补上缺列，迁移历史从此不可信。
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app import __version__
from app.api import pages
from app.api.router import api_router
from app.core.config import Settings, get_settings
from app.core.handlers import register_exception_handlers
from app.core.logging import TraceIdMiddleware, configure_logging

logger = logging.getLogger(__name__)

DESCRIPTION = """
智能旅游规划系统（SmartTrip）——输入出发地、目的地、时间与预算，
结合天气、历史人流量与当地活动，自动编排可执行的行程。

- 接口契约：[docs/api.md](../docs/api.md)
- 架构说明：[docs/architecture.md](../docs/architecture.md)
"""


def ensure_schema(settings: Settings) -> None:
    """非生产环境幂等建表，补齐「忘记跑迁移」的常见部署事故。

    只 `create_all`（缺表补表，已有表不动），不替代 alembic：
    列变更、数据迁移仍必须走 `alembic upgrade head`。prod 直接跳过。
    """
    if settings.app_env == "prod" or not settings.auto_create_schema:
        return
    from app.core.deps import get_engine
    from app.models import Base

    engine = get_engine()
    Base.metadata.create_all(bind=engine)
    _ensure_demo_columns(engine)
    logger.info("schema 已确保（create_all）env=%s", settings.app_env)


# 演示档位里「老库缺新列」的补列清单：(表, 列, 列定义)。
# `create_all` 只补表不补列，用户手里的旧 `smarttrip.db` 会缺这些列，
# 于是详情页/生成接口直接 500。这里补的只是带默认值的展示字段，
# 不涉及数据搬迁；正式环境仍应走 alembic。
_DEMO_COLUMNS: tuple[tuple[str, str, str], ...] = (
    ("itinerary", "must_visit_json", "TEXT NOT NULL DEFAULT '[]'"),
    ("itinerary", "arrival_time", "VARCHAR(5)"),
    ("itinerary", "departure_time", "VARCHAR(5)"),
)


def _ensure_demo_columns(engine: object) -> None:
    from sqlalchemy import inspect, text

    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    for table, column, ddl in _DEMO_COLUMNS:
        if table not in tables:
            continue
        existing = {col["name"] for col in inspector.get_columns(table)}
        if column in existing:
            continue
        with engine.begin() as conn:  # type: ignore[attr-defined]
            conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}"))
        logger.info("演示库补列：%s.%s", table, column)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings: Settings = app.state.settings
    try:
        ensure_schema(settings)
    except Exception:  # 建表失败不让进程起不来，请求期会给出具体错误
        logger.exception("启动建表失败，请检查 DATABASE_URL 或执行 alembic upgrade head")
    logger.info(
        "%s 启动完成 env=%s version=%s db=%s",
        settings.app_name,
        settings.app_env,
        settings.app_version,
        settings.database_url.split("@")[-1],
    )
    yield
    logger.info("%s 已关闭", settings.app_name)


def _install_asset_url(templates: Jinja2Templates, static_dir: Path) -> None:
    """给自研静态资源加 ?v=<mtime>，避免部署覆盖后浏览器还在跑旧 JS/CSS。

    实测教训：改完 explore.js 覆盖部署、服务端页面已更新，但用户浏览器仍用缓存里
    的旧脚本，「按钮在、点了却什么都没带回」会一直复现。按文件修改时间打戳，
    每次覆盖部署都会换 URL，缓存自然失效（进程内缓存，重启即重算）。
    """

    stamps: dict[str, int] = {}

    def asset_url(path: str) -> str:
        key = path.lstrip("/")
        if key not in stamps:
            try:
                stamps[key] = int((static_dir / key).stat().st_mtime)
            except OSError:
                stamps[key] = 0
        version = f"?v={stamps[key]}" if stamps[key] else ""
        return f"/static/{key}{version}"

    templates.env.globals["asset_url"] = asset_url


def create_app(settings: Settings | None = None) -> FastAPI:
    """应用工厂。测试里传入自定义 Settings，不必依赖真实 .env。"""
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    app = FastAPI(
        title="SmartTrip 智能旅游规划",
        description=DESCRIPTION,
        version=__version__,
        lifespan=lifespan,
    )

    # 模板与配置挂在 app.state 上：页面路由通过 request.app.state 取，便于测试替换
    app.state.settings = settings
    app.state.templates = Jinja2Templates(directory=str(settings.templates_dir))
    _install_asset_url(app.state.templates, settings.static_dir)

    app.add_middleware(TraceIdMiddleware)
    app.mount("/static", StaticFiles(directory=str(settings.static_dir)), name="static")

    register_exception_handlers(app)
    app.include_router(api_router)
    app.include_router(pages.router)

    return app


app = create_app()
