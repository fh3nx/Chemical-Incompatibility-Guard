"""Append-only audit logging and retroactive facility conflict scanner."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from chem_guard.db.models import AuditLog, InventoryItem, StorageZone, Tenant
from chem_guard.domain.engine import CompatibilityEngine, ZoneSnapshot
from chem_guard.domain.types import CabinetType, Phase, Verdict
from chem_guard.services.resolver import to_chemical_profile


def record_audit_event(
    session: Session,
    *,
    tenant_id: int,
    action: str,
    actor: str,
    chemical_input: str,
    resolved_cas: str | None,
    target_zone_code: str | None,
    verdict: str,
    rule_version: str,
    summary: str,
    details: dict | None = None,
) -> AuditLog:
    """Append an immutable safety event to `audit_logs`."""
    entry = AuditLog(
        tenant_id=tenant_id,
        action=action,
        actor=actor or "demo-user",
        chemical_input=chemical_input,
        resolved_cas=resolved_cas,
        target_zone_code=target_zone_code,
        verdict=verdict,
        rule_version=rule_version,
        summary=summary[:300],
        details=details or {},
    )
    session.add(entry)
    return entry


def scan_facility_conflicts(
    session: Session, tenant: Tenant, engine: CompatibilityEngine
) -> dict[str, Any]:
    """Retroactively re-check every stored bottle against the active rule version.

    Crucial for universal platforms: whenever safety rules are updated, admins
    run this scan to discover newly flagged conflicts across existing shelves.
    """
    zones = session.execute(
        select(StorageZone)
        .where(StorageZone.tenant_id == tenant.id)
        .order_by(StorageZone.code)
    ).scalars().all()

    items_by_zone: dict[int, list[InventoryItem]] = {z.id: [] for z in zones}
    for z in zones:
        items_by_zone[z.id] = list(z.inventory_items)

    issues: list[dict] = []
    total_items = 0
    total_checks = 0

    for zone in zones:
        zone_items = items_by_zone[zone.id]
        total_items += len(zone_items)

        cabinet_neighbors = [
            to_chemical_profile(item.chemical)
            for other in zones
            if other.id != zone.id
            and other.room == zone.room
            and other.cabinet == zone.cabinet
            for item in items_by_zone[other.id]
        ]
        room_neighbors = [
            to_chemical_profile(item.chemical)
            for other in zones
            if other.id != zone.id
            and other.room == zone.room
            and other.cabinet != zone.cabinet
            for item in items_by_zone[other.id]
        ]

        # Check each bottle against all OTHER bottles on the shelf (exclude self)
        for item in zone_items:
            other_profiles = [
                to_chemical_profile(other_item.chemical)
                for other_item in zone_items
                if other_item.id != item.id
            ]
            # Subtract 1 so the bottle isn't counted against capacity when auditing itself
            snapshot = ZoneSnapshot.from_chemicals(
                id=zone.id,
                code=zone.code,
                name=zone.name,
                building=zone.building,
                room=zone.room,
                cabinet=zone.cabinet,
                shelf=zone.shelf,
                cabinet_type=CabinetType(zone.cabinet_type),
                capacity_items=zone.capacity_items,
                current_items=max(0, len(zone_items) - 1),
                chemicals=other_profiles,
                allowed_phases=frozenset(Phase(p) for p in zone.allowed_phases),
                cabinet_neighbor_chemicals=cabinet_neighbors,
                room_neighbor_chemicals=room_neighbors,
            )
            result = engine.evaluate_placement(to_chemical_profile(item.chemical), snapshot)
            total_checks += result.checks_performed
            if result.verdict != Verdict.ALLOW:
                issues.append(
                    {
                        "zone_code": zone.code,
                        "zone_name": zone.name,
                        "item_id": item.id,
                        "container_label": item.container_label,
                        "chemical_name": item.chemical.name,
                        "cas_number": item.chemical.cas_number,
                        "verdict": result.verdict.value,
                        "findings": [
                            {
                                "rule_id": f.rule_id,
                                "rule_kind": f.rule_kind,
                                "severity": f.severity.value,
                                "scope": f.scope.value,
                                "hazard_summary": f.hazard_summary,
                                "existing_chemicals": list(f.existing_chemicals),
                                "citation": f.citation,
                            }
                            for f in result.findings
                        ],
                    }
                )

    return {
        "rule_version": engine.rule_version,
        "zones_scanned": len(zones),
        "items_scanned": total_items,
        "checks_performed": total_checks,
        "conflict_count": len(issues),
        "status": "HEALTHY" if not issues else "CONFLICTS_FOUND",
        "issues": issues,
    }
