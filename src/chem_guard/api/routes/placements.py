"""Placement verification, atomic store, move, remove, and facility scan endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from chem_guard.api.deps import get_current_tenant, get_db
from chem_guard.api.routes.chemicals import serialize_chemical
from chem_guard.api.schemas import (
    FindingOut,
    PlacementCheckRequest,
    PlacementMoveRequest,
    PlacementResponse,
    PlacementStoreRequest,
    ResolutionOut,
    ZoneRecommendationOut,
)
from chem_guard.db.models import Tenant
from chem_guard.services.audit import scan_facility_conflicts
from chem_guard.services.placement import (
    PlacementConflictError,
    PlacementOutcome,
    ZoneNotFoundError,
    build_engine,
    check_placement,
    move_inventory_item,
    remove_inventory_item,
    store_chemical_atomically,
)

router = APIRouter(prefix="/placements", tags=["placements"])


def _serialize_outcome(outcome: PlacementOutcome) -> PlacementResponse:
    res = outcome.resolution
    ev = outcome.evaluation
    return PlacementResponse(
        verdict=ev.verdict,
        rule_version=ev.rule_version,
        zone_id=ev.zone_id,
        zone_code=ev.zone_code,
        zone_name=ev.zone_name,
        is_compatible_cabinet=ev.is_compatible_cabinet,
        has_capacity=ev.has_capacity,
        checks_performed=ev.checks_performed,
        resolution=ResolutionOut(
            query=res.query,
            matched=res.chemical is not None,
            matched_by=res.matched_by,
            cas_error=res.cas_error,
            suggestions=list(res.suggestions),
            chemical=serialize_chemical(res.chemical) if res.chemical else None,
        ),
        findings=[
            FindingOut(
                rule_kind=f.rule_kind,
                rule_id=f.rule_id,
                severity=f.severity,
                scope=f.scope,
                trigger_a=f.trigger_a,
                trigger_b=f.trigger_b,
                existing_chemicals=list(f.existing_chemicals),
                hazard_summary=f.hazard_summary,
                reaction_detail=f.reaction_detail,
                mitigation=f.mitigation,
                citation=f.citation,
            )
            for f in ev.findings
        ],
        exemptions_applied=list(ev.exemptions_applied),
        recommendations=[
            ZoneRecommendationOut(
                zone_id=r.zone_id,
                zone_code=r.zone_code,
                zone_name=r.zone_name,
                cabinet_type=r.cabinet_type,
                verdict=r.verdict,
                score=r.score,
                reasons=list(r.reasons),
                remaining_capacity=r.remaining_capacity,
                caution_count=r.caution_count,
            )
            for r in outcome.recommendations
        ],
        stored_item_id=outcome.stored_item.id if outcome.stored_item else None,
        container_label=outcome.stored_item.container_label if outcome.stored_item else None,
    )


@router.post("/check", response_model=PlacementResponse)
def check_placement_endpoint(
    payload: PlacementCheckRequest,
    tenant: Tenant = Depends(get_current_tenant),
    session: Session = Depends(get_db),
) -> PlacementResponse:
    """Dry-run check: returns ALLOW / CAUTION / BLOCK / MANUAL_REVIEW + safe alternatives."""
    try:
        outcome = check_placement(
            session,
            tenant,
            chemical_query=payload.chemical_query,
            zone_code=payload.zone_code,
            actor=payload.actor,
        )
    except ZoneNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return _serialize_outcome(outcome)


@router.post(
    "/store",
    response_model=PlacementResponse,
    status_code=status.HTTP_201_CREATED,
)
def store_chemical_endpoint(
    payload: PlacementStoreRequest,
    tenant: Tenant = Depends(get_current_tenant),
    session: Session = Depends(get_db),
) -> PlacementResponse | JSONResponse:
    """Atomically lock the zone, re-check compatibility, and commit only if safe."""
    try:
        outcome = store_chemical_atomically(
            session,
            tenant,
            chemical_query=payload.chemical_query,
            zone_code=payload.zone_code,
            container_label=payload.container_label,
            quantity=payload.quantity,
            unit=payload.unit,
            concentration_pct=payload.concentration_pct,
            acknowledge_caution=payload.acknowledge_caution,
            actor=payload.actor,
        )
    except ZoneNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PlacementConflictError as exc:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=_serialize_outcome(exc.outcome).model_dump(mode="json"),
        )
    return _serialize_outcome(outcome)


@router.post("/items/{item_id}/move", response_model=PlacementResponse)
def move_item_endpoint(
    item_id: int,
    payload: PlacementMoveRequest,
    tenant: Tenant = Depends(get_current_tenant),
    session: Session = Depends(get_db),
) -> PlacementResponse | JSONResponse:
    """Atomically verify and relocate an existing stored bottle to another zone."""
    try:
        outcome = move_inventory_item(
            session,
            tenant,
            item_id=item_id,
            target_zone_code=payload.target_zone_code,
            acknowledge_caution=payload.acknowledge_caution,
            actor=payload.actor,
        )
    except ZoneNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PlacementConflictError as exc:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=_serialize_outcome(exc.outcome).model_dump(mode="json"),
        )
    return _serialize_outcome(outcome)


@router.delete("/items/{item_id}")
def remove_item_endpoint(
    item_id: int,
    actor: str = "demo-user",
    tenant: Tenant = Depends(get_current_tenant),
    session: Session = Depends(get_db),
) -> dict:
    try:
        return remove_inventory_item(session, tenant, item_id=item_id, actor=actor)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/audit-scan")
def scan_facility_endpoint(
    tenant: Tenant = Depends(get_current_tenant),
    session: Session = Depends(get_db),
) -> dict:
    """Retroactively re-verify every stored chemical across all zones."""
    engine = build_engine(session)
    return scan_facility_conflicts(session, tenant, engine)
