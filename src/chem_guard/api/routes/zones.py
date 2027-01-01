"""Storage zone inspection and creation endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from chem_guard.api.deps import get_current_tenant, get_db
from chem_guard.api.routes.chemicals import serialize_chemical
from chem_guard.api.schemas import InventoryItemOut, ZoneCreateRequest, ZoneOut
from chem_guard.db.models import StorageZone, Tenant
from chem_guard.domain.types import CabinetType, Phase

router = APIRouter(prefix="/zones", tags=["zones"])


def serialize_zone(zone: StorageZone) -> ZoneOut:
    active_groups: set[str] = set()
    items_out: list[InventoryItemOut] = []
    for item in sorted(zone.inventory_items, key=lambda i: (i.chemical.name, i.id)):
        active_groups.update(g.code for g in item.chemical.reactivity_groups)
        items_out.append(
            InventoryItemOut(
                id=item.id,
                container_label=item.container_label,
                quantity=item.quantity,
                unit=item.unit,
                concentration_pct=item.concentration_pct,
                placed_by=item.placed_by,
                placed_at=item.placed_at,
                chemical=serialize_chemical(item.chemical),
            )
        )
    count = len(items_out)
    return ZoneOut(
        id=zone.id,
        code=zone.code,
        name=zone.name,
        building=zone.building,
        room=zone.room,
        cabinet=zone.cabinet,
        shelf=zone.shelf,
        cabinet_type=CabinetType(zone.cabinet_type),
        capacity_items=zone.capacity_items,
        current_items=count,
        remaining_capacity=max(0, zone.capacity_items - count),
        allowed_phases=[Phase(p) for p in zone.allowed_phases],
        active_groups=sorted(active_groups),
        items=items_out,
    )


@router.get("", response_model=list[ZoneOut])
def list_zones(
    tenant: Tenant = Depends(get_current_tenant),
    session: Session = Depends(get_db),
) -> list[ZoneOut]:
    zones = session.execute(
        select(StorageZone)
        .where(StorageZone.tenant_id == tenant.id)
        .order_by(StorageZone.code)
    ).scalars().all()
    return [serialize_zone(z) for z in zones]


@router.post("", response_model=ZoneOut, status_code=status.HTTP_201_CREATED)
def create_zone(
    payload: ZoneCreateRequest,
    tenant: Tenant = Depends(get_current_tenant),
    session: Session = Depends(get_db),
) -> ZoneOut:
    code = payload.code.strip().upper()
    existing = session.execute(
        select(StorageZone).where(
            StorageZone.tenant_id == tenant.id,
            StorageZone.code == code,
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(status_code=409, detail=f"Zone '{code}' already exists.")

    zone = StorageZone(
        tenant_id=tenant.id,
        code=code,
        name=payload.name.strip(),
        building=payload.building.strip(),
        room=payload.room.strip(),
        cabinet=payload.cabinet.strip().upper(),
        shelf=payload.shelf.strip().upper(),
        cabinet_type=payload.cabinet_type.value,
        capacity_items=payload.capacity_items,
        allowed_phases=[p.value for p in payload.allowed_phases],
    )
    session.add(zone)
    session.commit()
    session.refresh(zone)
    return serialize_zone(zone)
