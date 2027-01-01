"""FastAPI application factory and CLI entry point."""

from __future__ import annotations

from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from chem_guard.api.routes import chemicals, placements, rules, zones
from chem_guard.config import Settings, get_settings
from chem_guard.db.session import DatabaseManager
from chem_guard.seed.seed_data import seed_database


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or get_settings()
    db_manager = DatabaseManager(cfg.database_url)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        db_manager.create_schema()
        if cfg.auto_seed:
            with db_manager.session_factory() as session:
                seed_database(session)
        yield
        db_manager.engine.dispose()

    app = FastAPI(
        title=cfg.app_name,
        version="0.1.0",
        description=(
            "Deterministic, fail-closed chemical storage incompatibility guard "
            "with multi-group rules, CAS check-digit validation, specific CAS overrides, "
            "atomic zone locking, alternative safe-zone routing, and audit logging."
        ),
        lifespan=lifespan,
    )
    app.state.settings = cfg
    app.state.db_manager = db_manager

    app.include_router(chemicals.router, prefix=cfg.api_prefix)
    app.include_router(zones.router, prefix=cfg.api_prefix)
    app.include_router(placements.router, prefix=cfg.api_prefix)
    app.include_router(rules.router, prefix=cfg.api_prefix)

    @app.get("/api/health", tags=["health"])
    def health() -> dict:
        return {"status": "ok", "service": cfg.app_name}

    if cfg.frontend_dir.exists():
        app.mount(
            "/static",
            StaticFiles(directory=str(cfg.frontend_dir)),
            name="static",
        )

        @app.get("/", include_in_schema=False)
        def serve_dashboard():
            return FileResponse(cfg.frontend_dir / "index.html")

    return app


app = create_app()


def run_cli() -> None:
    uvicorn.run("chem_guard.main:app", host="127.0.0.1", port=8000, reload=True)
