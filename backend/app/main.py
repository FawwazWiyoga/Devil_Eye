"""FastAPI application entrypoint for CCTV Vision v2."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from backend.app.api.routes import AppStateManager, create_router
from backend.app.config import FRONTEND_DIR, AppSettings
from backend.app.utils.logger import setup_logging


def create_app() -> FastAPI:
    settings = AppSettings()
    setup_logging(log_dir=settings.logs_dir, level=settings.log_level)
    state = AppStateManager(settings)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        state.stop_active()
        await state.close_async()

    app = FastAPI(
        title="CCTV Vision — Nationwide Public CCTV Monitoring Platform",
        version="2.0.0",
        lifespan=lifespan,
    )
    app.state.manager = state
    app.include_router(create_router(state))

    if FRONTEND_DIR.exists():
        app.mount(
            "/",
            StaticFiles(directory=str(FRONTEND_DIR), html=True),
            name="frontend",
        )

    return app


app = create_app()
