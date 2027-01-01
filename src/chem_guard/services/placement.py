"""Placement orchestration service: snapshots, dry-run check, atomic store, move, remove."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from chem_guard.db.models import (
    GroupRuleModel,
    InventoryItem,
    PairOverrideModel,
    RuleVersion,
    StorageZone,
    Tenant,
)
from chem_guard.db.session import acquire_zone_write_lock
from chem_guard.domain.engine import (
    CompatibilityEngine,
    ConflictFinding,
    EvaluationResult,
    GroupRule,
    PairOverride,
    ZoneRecommendation,
    ZoneSnapshot,
)
from chem_guard.domain.types import CabinetType, Phase, Scope, Severity, Verdict
from chem_guard.services.audit import record_audit_event
from chem_guard.services.resolver import (
    ResolutionResult,
    resolve_chemical_query,
    to_chemical_profile,
)


class ZoneNotFoundError(LookupError):
    """Raised when a requested storage zone code does not exist."""


class PlacementConflictError(RuntimeError):
    """Raised when attempting to commit an unsafe or unreviewed placement."""

    def __init__(self, outcome: PlacementOutcome) -> None:
        super().__init__(f"Placement rejected with verdict {outcome.evaluation.verdict.value}")
        self.outcome = outcome


@dataclass(frozen=True)
class PlacementOutcome:
    resolution: ResolutionResult
    evaluation: EvaluationResult
    recommendations: tuple[ZoneRecommendation, ...]
    stored_item: InventoryItem | None = None


def get_active_rule_version(session: Session) -> RuleVersion:
    rv = session.execute(
        select(RuleVersion)
        .where(RuleVersion.is_active.is_(True))
        .order_by(RuleVersion.id.desc())
    ).scalars().first()
    if rv is None:
        raise RuntimeError("No active rule version found. Did the database seed run?")
    return rv


def build_engine(session: Session) -> CompatibilityEngine:
    """Load the active versioned ruleset into a fresh deterministic engine."""
    rv = get_active_rule_version(session)
    group_rows = session.execute(
        select(GroupRuleModel).where(GroupRuleModel.rule_version_id == rv.id)
    ).scalars().all()
    override_rows = session.execute(
        select(PairOverrideModel).where(PairOverrideModel.rule_version_id == rv.id)
    ).scalars().all()

    return CompatibilityEngine(
        group_rules=[
            GroupRule(
                id=row.id,
                group_a=row.group_a_code,
                group_b=row.group_b_code,
                severity=Severity(row.severity),
                scope=Scope(row.scope),
                hazard_summary=row.hazard_summary,
                reaction_detail=row.reaction_detail,
                mitigation=row.mitigation,
                citation=row.citation,
            )
            for row in group_rows
        ],
        pair_overrides=[
            PairOverride(
                id=row.id,
                cas_a=row.cas_a,
                cas_b=row.cas_b,
                severity=Severity(row.severity),
                scope=Scope(row.scope),
                hazard_summary=row.hazard_summary,
                reaction_detail=row.reaction_detail,
                mitigation=row.mitigation,
                citation=row.citation,
            )
            for row in override_rows
        ],
        rule_version=rv.version,
    )


def build_zone_snapshots(
    session: Session,
    tenant_id: int,
    exclude_item_id: int | None = None,
) -> list[ZoneSnapshot]:
    """Build read-only snapshots for every storage zone including cabinet/room neighbors."""
    zones = session.execute(
        select(StorageZone)
        .where(StorageZone.tenant_id == tenant_id)
        .order_by(StorageZone.code)
    ).scalars().all()

    zone_items: dict[int, list[InventoryItem]] = {}
    for zone in zones:
        zone_items[zone.id] = [
            item
            for item in zone.inventory_items
            if exclude_item_id is None or item.id != exclude_item_id
        ]

    snapshots: list[ZoneSnapshot] = []
    for zone in zones:
        items_here = zone_items[zone.id]
        cabinet_neighbors = [
            to_chemical_profile(it.chemical)
            for other in zones
            if other.id != zone.id
            and other.room == zone.room
            and other.cabinet == zone.cabinet
            for it in zone_items[other.id]
        ]
        room_neighbors = [
            to_chemical_profile(it.chemical)
            for other in zones
            if other.id != zone.id
            and other.room == zone.room
            and other.cabinet != zone.cabinet
            for it in zone_items[other.id]
        ]
        snapshots.append(
            ZoneSnapshot.from_chemicals(
                id=zone.id,
                code=zone.code,
                name=zone.name,
                building=zone.building,
                room=zone.room,
                cabinet=zone.cabinet,
                shelf=zone.shelf,
                cabinet_type=CabinetType(zone.cabinet_type),
                capacity_items=zone.capacity_items,
                current_items=len(items_here),
                chemicals=[to_chemical_profile(it.chemical) for it in items_here],
                allowed_phases=frozenset(Phase(p) for p in zone.allowed_phases),
                cabinet_neighbor_chemicals=cabinet_neighbors,
                room_neighbor_chemicals=room_neighbors,
            )
        )
    return snapshots


def _unknown_chemical_evaluation(
    target_zone: StorageZone,
    resolution: ResolutionResult,
    rule_version: str,
) -> EvaluationResult:
    detail = resolution.cas_error or (
        f"'{resolution.query}' is not registered in the verified chemical catalog. "
        "Safety policy fails closed: unknown substances are NEVER approved automatically."
    )
    if resolution.suggestions:
        detail += f" Did you mean: {', '.join(resolution.suggestions)}?"
    finding = ConflictFinding(
        rule_kind="FAIL_CLOSED",
        rule_id="FC-UNKNOWN",
        severity=Severity.MANUAL_REVIEW,
        scope=Scope.SAME_SHELF,
        trigger_a=resolution.query,
        trigger_b="NOT_IN_CATALOG",
        existing_chemicals=(),
        hazard_summary=(
            "Invalid CAS check digit" if resolution.cas_error else "Unknown / unregistered chemical"
        ),
        reaction_detail=detail,
        mitigation="Verify the chemical identity & SDS, register it with reactivity groups, or request EHS officer review.",
        citation="Fail-Closed Safety Policy (Zero-Guesswork Verification)",
    )
    return EvaluationResult(
        verdict=Verdict.MANUAL_REVIEW,
        zone_id=target_zone.id,
        zone_code=target_zone.code,
        zone_name=target_zone.name,
        findings=(finding,),
        checks_performed=0,
        rule_version=rule_version,
        is_compatible_cabinet=False,
        has_capacity=len(target_zone.inventory_items) < target_zone.capacity_items,
    )


def _evaluate_internal(
    session: Session,
    tenant: Tenant,
    chemical_query: str,
    zone_code: str,
    exclude_item_id: int | None = None,
) -> tuple[PlacementOutcome, StorageZone, CompatibilityEngine]:
    target_zone = session.execute(
        select(StorageZone).where(
            StorageZone.tenant_id == tenant.id,
            StorageZone.code == zone_code.strip().upper(),
        )
    ).scalar_one_or_none()
    if target_zone is None:
        raise ZoneNotFoundError(f"Storage zone '{zone_code}' not found.")

    engine = build_engine(session)
    resolution = resolve_chemical_query(session, chemical_query)

    if resolution.chemical is None:
        evaluation = _unknown_chemical_evaluation(
            target_zone, resolution, engine.rule_version
        )
        return (
            PlacementOutcome(
                resolution=resolution,
                evaluation=evaluation,
                recommendations=(),
            ),
            target_zone,
            engine,
        )

    snapshots = build_zone_snapshots(session, tenant.id, exclude_item_id=exclude_item_id)
    target_snap = next(s for s in snapshots if s.id == target_zone.id)
    incoming_profile = to_chemical_profile(resolution.chemical)

    evaluation = engine.evaluate_placement(incoming_profile, target_snap)
    recommendations = engine.recommend_zones(
        incoming_profile,
        snapshots,
        exclude_zone_id=target_zone.id,
        limit=3,
    )
    return (
        PlacementOutcome(
            resolution=resolution,
            evaluation=evaluation,
            recommendations=tuple(recommendations),
        ),
        target_zone,
        engine,
    )


def check_placement(
    session: Session,
    tenant: Tenant,
    *,
    chemical_query: str,
    zone_code: str,
    actor: str = "demo-user",
) -> PlacementOutcome:
    """Dry-run compatibility check (logs audit event without modifying inventory)."""
    outcome, target_zone, engine = _evaluate_internal(
        session, tenant, chemical_query, zone_code
    )
    summary = (
        outcome.evaluation.findings[0].hazard_summary
        if outcome.evaluation.findings
        else f"Safe to store in {target_zone.code}"
    )
    record_audit_event(
        session,
        tenant_id=tenant.id,
        action="CHECK",
        actor=actor,
        chemical_input=chemical_query,
        resolved_cas=outcome.resolution.chemical.cas_number if outcome.resolution.chemical else None,
        target_zone_code=target_zone.code,
        verdict=outcome.evaluation.verdict.value,
        rule_version=engine.rule_version,
        summary=summary,
        details={
            "checks_performed": outcome.evaluation.checks_performed,
            "finding_ids": [f.rule_id for f in outcome.evaluation.findings],
            "recommendations": [r.zone_code for r in outcome.recommendations],
        },
    )
    session.commit()
    return outcome


def store_chemical_atomically(
    session: Session,
    tenant: Tenant,
    *,
    chemical_query: str,
    zone_code: str,
    container_label: str = "",
    quantity: float = 1.0,
    unit: str = "L",
    concentration_pct: float | None = None,
    acknowledge_caution: bool = False,
    actor: str = "demo-user",
) -> PlacementOutcome:
    """Atomically lock the zone, re-evaluate compatibility, and store if safe.

    Prevents TOCTOU race conditions when two operators commit simultaneously.
    """
    target_zone = session.execute(
        select(StorageZone).where(
            StorageZone.tenant_id == tenant.id,
            StorageZone.code == zone_code.strip().upper(),
        )
    ).scalar_one_or_none()
    if target_zone is None:
        raise ZoneNotFoundError(f"Storage zone '{zone_code}' not found.")

    # Exclusive zone lock BEFORE re-reading shelf contents
    acquire_zone_write_lock(session, StorageZone, target_zone.id)
    session.expire_all()

    outcome, target_zone, engine = _evaluate_internal(
        session, tenant, chemical_query, zone_code
    )
    verdict = outcome.evaluation.verdict

    if verdict == Verdict.BLOCK or verdict == Verdict.MANUAL_REVIEW:
        summary = outcome.evaluation.findings[0].hazard_summary
        record_audit_event(
            session,
            tenant_id=tenant.id,
            action="STORE_REJECTED",
            actor=actor,
            chemical_input=chemical_query,
            resolved_cas=(
                outcome.resolution.chemical.cas_number if outcome.resolution.chemical else None
            ),
            target_zone_code=target_zone.code,
            verdict=verdict.value,
            rule_version=engine.rule_version,
            summary=summary,
            details={
                "finding_ids": [f.rule_id for f in outcome.evaluation.findings],
                "recommendations": [r.zone_code for r in outcome.recommendations],
            },
        )
        session.commit()
        raise PlacementConflictError(outcome)

    if verdict == Verdict.CAUTION and not acknowledge_caution:
        record_audit_event(
            session,
            tenant_id=tenant.id,
            action="STORE_CAUTION_HOLD",
            actor=actor,
            chemical_input=chemical_query,
            resolved_cas=outcome.resolution.chemical.cas_number if outcome.resolution.chemical else None,
            target_zone_code=target_zone.code,
            verdict=verdict.value,
            rule_version=engine.rule_version,
            summary="Awaiting caution acknowledgment before storing.",
            details={"finding_ids": [f.rule_id for f in outcome.evaluation.findings]},
        )
        session.commit()
        raise PlacementConflictError(outcome)

    assert outcome.resolution.chemical is not None
    chem = outcome.resolution.chemical
    label = container_label.strip() or f"BOT-{chem.formula or 'CHEM'}-{target_zone.code}"
    item = InventoryItem(
        tenant_id=tenant.id,
        zone_id=target_zone.id,
        chemical_id=chem.id,
        container_label=label,
        quantity=quantity,
        unit=unit,
        concentration_pct=concentration_pct,
        placed_by=actor,
    )
    session.add(item)
    session.flush()

    record_audit_event(
        session,
        tenant_id=tenant.id,
        action="STORED",
        actor=actor,
        chemical_input=chemical_query,
        resolved_cas=chem.cas_number,
        target_zone_code=target_zone.code,
        verdict=verdict.value,
        rule_version=engine.rule_version,
        summary=f"Stored {chem.name} ({label}) in {target_zone.code}.",
        details={
            "item_id": item.id,
            "quantity": quantity,
            "unit": unit,
            "caution_acknowledged": acknowledge_caution,
        },
    )
    session.commit()
    return PlacementOutcome(
        resolution=outcome.resolution,
        evaluation=outcome.evaluation,
        recommendations=outcome.recommendations,
        stored_item=item,
    )


def move_inventory_item(
    session: Session,
    tenant: Tenant,
    *,
    item_id: int,
    target_zone_code: str,
    acknowledge_caution: bool = False,
    actor: str = "demo-user",
) -> PlacementOutcome:
    """Atomically verify and move an existing bottle to a new zone."""
    item = session.execute(
        select(InventoryItem).where(
            InventoryItem.id == item_id,
            InventoryItem.tenant_id == tenant.id,
        )
    ).scalar_one_or_none()
    if item is None:
        raise LookupError(f"Inventory item #{item_id} not found.")

    target_zone = session.execute(
        select(StorageZone).where(
            StorageZone.tenant_id == tenant.id,
            StorageZone.code == target_zone_code.strip().upper(),
        )
    ).scalar_one_or_none()
    if target_zone is None:
        raise ZoneNotFoundError(f"Storage zone '{target_zone_code}' not found.")

    acquire_zone_write_lock(session, StorageZone, target_zone.id)
    session.expire_all()
    item = session.get(InventoryItem, item_id)
    assert item is not None

    outcome, target_zone, engine = _evaluate_internal(
        session,
        tenant,
        item.chemical.cas_number,
        target_zone.code,
        exclude_item_id=item.id,
    )
    if outcome.evaluation.verdict in {Verdict.BLOCK, Verdict.MANUAL_REVIEW} or (
        outcome.evaluation.verdict == Verdict.CAUTION and not acknowledge_caution
    ):
        record_audit_event(
            session,
            tenant_id=tenant.id,
            action="MOVE_REJECTED",
            actor=actor,
            chemical_input=item.chemical.name,
            resolved_cas=item.chemical.cas_number,
            target_zone_code=target_zone.code,
            verdict=outcome.evaluation.verdict.value,
            rule_version=engine.rule_version,
            summary=outcome.evaluation.findings[0].hazard_summary,
            details={"item_id": item.id},
        )
        session.commit()
        raise PlacementConflictError(outcome)

    old_code = item.zone.code
    item.zone_id = target_zone.id
    record_audit_event(
        session,
        tenant_id=tenant.id,
        action="MOVED",
        actor=actor,
        chemical_input=item.chemical.name,
        resolved_cas=item.chemical.cas_number,
        target_zone_code=target_zone.code,
        verdict=outcome.evaluation.verdict.value,
        rule_version=engine.rule_version,
        summary=f"Moved {item.chemical.name} ({item.container_label}) from {old_code} to {target_zone.code}.",
        details={"item_id": item.id, "from_zone": old_code},
    )
    session.commit()
    return PlacementOutcome(
        resolution=outcome.resolution,
        evaluation=outcome.evaluation,
        recommendations=outcome.recommendations,
        stored_item=item,
    )


def remove_inventory_item(
    session: Session,
    tenant: Tenant,
    *,
    item_id: int,
    actor: str = "demo-user",
) -> dict:
    item = session.execute(
        select(InventoryItem).where(
            InventoryItem.id == item_id,
            InventoryItem.tenant_id == tenant.id,
        )
    ).scalar_one_or_none()
    if item is None:
        raise LookupError(f"Inventory item #{item_id} not found.")

    rv = get_active_rule_version(session)
    zone_code = item.zone.code
    chem_name = item.chemical.name
    cas = item.chemical.cas_number
    label = item.container_label

    session.delete(item)
    record_audit_event(
        session,
        tenant_id=tenant.id,
        action="REMOVED",
        actor=actor,
        chemical_input=chem_name,
        resolved_cas=cas,
        target_zone_code=zone_code,
        verdict="ALLOW",
        rule_version=rv.version,
        summary=f"Removed {chem_name} ({label}) from {zone_code}.",
        details={"item_id": item_id},
    )
    session.commit()
    return {"removed": True, "item_id": item_id, "chemical_name": chem_name, "zone_code": zone_code}
