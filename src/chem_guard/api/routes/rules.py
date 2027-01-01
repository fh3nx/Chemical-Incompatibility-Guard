"""Rule transparency, reactivity groups, audit log, and demo reset endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from chem_guard.api.deps import get_current_tenant, get_db
from chem_guard.api.schemas import (
    AuditLogOut,
    GroupRuleOut,
    PairOverrideOut,
    ReactivityGroupOut,
)
from chem_guard.db.models import (
    AuditLog,
    Chemical,
    GroupRuleModel,
    PairOverrideModel,
    ReactivityGroup,
    Tenant,
)
from chem_guard.domain.types import Scope, Severity
from chem_guard.seed.seed_data import reset_demo_data
from chem_guard.services.placement import get_active_rule_version

router = APIRouter(tags=["rules-and-audit"])


@router.get("/groups", response_model=list[ReactivityGroupOut])
def list_groups(session: Session = Depends(get_db)) -> list[ReactivityGroupOut]:
    rows = session.execute(
        select(ReactivityGroup).order_by(ReactivityGroup.code)
    ).scalars().all()
    return [
        ReactivityGroupOut(
            code=r.code, name=r.name, description=r.description, color_hex=r.color_hex
        )
        for r in rows
    ]


@router.get("/rules/groups", response_model=list[GroupRuleOut])
def list_group_rules(session: Session = Depends(get_db)) -> list[GroupRuleOut]:
    rv = get_active_rule_version(session)
    rows = session.execute(
        select(GroupRuleModel)
        .where(GroupRuleModel.rule_version_id == rv.id)
        .order_by(GroupRuleModel.group_a_code, GroupRuleModel.group_b_code)
    ).scalars().all()
    return [
        GroupRuleOut(
            id=r.id,
            group_a=r.group_a_code,
            group_b=r.group_b_code,
            severity=Severity(r.severity),
            scope=Scope(r.scope),
            hazard_summary=r.hazard_summary,
            reaction_detail=r.reaction_detail,
            mitigation=r.mitigation,
            citation=r.citation,
        )
        for r in rows
    ]


@router.get("/rules/overrides", response_model=list[PairOverrideOut])
def list_pair_overrides(session: Session = Depends(get_db)) -> list[PairOverrideOut]:
    rv = get_active_rule_version(session)
    chems_by_cas = {
        c.cas_number: c.name
        for c in session.execute(select(Chemical)).scalars().all()
    }
    rows = session.execute(
        select(PairOverrideModel)
        .where(PairOverrideModel.rule_version_id == rv.id)
        .order_by(PairOverrideModel.cas_a, PairOverrideModel.cas_b)
    ).scalars().all()
    return [
        PairOverrideOut(
            id=r.id,
            cas_a=r.cas_a,
            cas_b=r.cas_b,
            chemical_a_name=chems_by_cas.get(r.cas_a),
            chemical_b_name=chems_by_cas.get(r.cas_b),
            severity=Severity(r.severity),
            scope=Scope(r.scope),
            hazard_summary=r.hazard_summary,
            reaction_detail=r.reaction_detail,
            mitigation=r.mitigation,
            citation=r.citation,
        )
        for r in rows
    ]


@router.get("/audit", response_model=list[AuditLogOut])
def list_audit_logs(
    limit: int = Query(50, ge=1, le=200),
    tenant: Tenant = Depends(get_current_tenant),
    session: Session = Depends(get_db),
) -> list[AuditLogOut]:
    rows = session.execute(
        select(AuditLog)
        .where(AuditLog.tenant_id == tenant.id)
        .order_by(AuditLog.id.desc())
        .limit(limit)
    ).scalars().all()
    return [
        AuditLogOut(
            id=r.id,
            action=r.action,
            actor=r.actor,
            chemical_input=r.chemical_input,
            resolved_cas=r.resolved_cas,
            target_zone_code=r.target_zone_code,
            verdict=r.verdict,
            rule_version=r.rule_version,
            summary=r.summary,
            details=r.details,
            created_at=r.created_at,
        )
        for r in rows
    ]


@router.post("/demo/reset")
def reset_demo_endpoint(
    request: Request,
    session: Session = Depends(get_db),
) -> dict:
    """Restore clean starting inventory and audit log for repeat class demos."""
    if not request.app.state.settings.allow_demo_reset:
        raise HTTPException(status_code=403, detail="Demo reset is disabled.")
    reset_demo_data(session)
    return {"reset": True, "message": "Demo inventory and audit logs restored to baseline."}
