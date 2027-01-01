"""FastAPI dependencies injected from app.state (easy to override in tests)."""

from __future__ import annotations

from collections.abc import Generator

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from chem_guard.db.models import Tenant
from chem_guard.seed.seed_data import DEFAULT_TENANT_SLUG


def get_db(request: Request) -> Generator[Session, None, None]:
    db_manager = request.app.state.db_manager
    yield from db_manager.get_session()


def get_current_tenant(
    request: Request,
    session: Session = Depends(get_db),
) -> Tenant:
    """Resolve active tenant via header or default demo tenant.

    In a production multi-tenant deployment, derive tenant_id from a verified
    JWT claim rather than trusting a raw client header.
    """
    slug = request.headers.get("X-Tenant-Slug", DEFAULT_TENANT_SLUG).strip() or DEFAULT_TENANT_SLUG
    tenant = session.execute(select(Tenant).where(Tenant.slug == slug)).scalar_one_or_none()
    if tenant is None:
        raise HTTPException(status_code=404, detail=f"Tenant '{slug}' not found.")
    return tenant
