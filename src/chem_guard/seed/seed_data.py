"""JSON-backed seed loader for class demonstrations and starter testing.

All editable chemicals, reactivity rules, storage cabinets, and starting bottles
live in plain JSON files under `data/`:
    - data/reagents.json  (hazard groups + chemicals)
    - data/rules.json     (group rules + CAS-specific overrides)
    - data/zones.json     (tenant + cabinets + starting bottles)

You can add or edit data in those JSON files without modifying Python code.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from chem_guard.config import PROJECT_ROOT
from chem_guard.db.models import (
    AuditLog,
    Chemical,
    ChemicalAlias,
    GroupRuleModel,
    InventoryItem,
    PairOverrideModel,
    ReactivityGroup,
    RuleVersion,
    StorageZone,
    Tenant,
)
from chem_guard.domain.cas import validate_cas
from chem_guard.domain.engine import canonical_pair

DATA_DIR = PROJECT_ROOT / "data"


def _load_json(filename: str) -> dict[str, Any]:
    path = DATA_DIR / filename
    return json.loads(path.read_text(encoding="utf-8"))


_ZONES_DATA = _load_json("zones.json")
_RULES_DATA = _load_json("rules.json")

DEFAULT_TENANT_SLUG: str = _ZONES_DATA["default_tenant"]["slug"]
DEFAULT_TENANT_NAME: str = _ZONES_DATA["default_tenant"]["name"]
ACTIVE_RULE_VERSION: str = _RULES_DATA["active_rule_version"]


def _seed_reference_data(
    session: Session, data_dir: Path = DATA_DIR
) -> tuple[Tenant, RuleVersion, dict[str, Any], dict[str, Any]]:
    reagents_data = json.loads((data_dir / "reagents.json").read_text(encoding="utf-8"))
    rules_data = json.loads((data_dir / "rules.json").read_text(encoding="utf-8"))
    zones_data = json.loads((data_dir / "zones.json").read_text(encoding="utf-8"))

    tenant_cfg = zones_data["default_tenant"]
    tenant = session.execute(
        select(Tenant).where(Tenant.slug == tenant_cfg["slug"])
    ).scalar_one_or_none()
    if tenant is None:
        tenant = Tenant(slug=tenant_cfg["slug"], name=tenant_cfg["name"])
        session.add(tenant)
        session.flush()

    rv_str = rules_data["active_rule_version"]
    rule_version = session.execute(
        select(RuleVersion).where(RuleVersion.version == rv_str)
    ).scalar_one_or_none()
    if rule_version is None:
        rule_version = RuleVersion(
            version=rv_str,
            description=rules_data.get("description", "JSON-loaded compatibility rules."),
            is_active=True,
        )
        session.add(rule_version)
        session.flush()

    groups_by_code: dict[str, ReactivityGroup] = {}
    for g in reagents_data["reactivity_groups"]:
        grp = session.get(ReactivityGroup, g["code"])
        if grp is None:
            grp = ReactivityGroup(
                code=g["code"],
                name=g["name"],
                description=g["description"],
                color_hex=g.get("color_hex", "#64748b"),
            )
            session.add(grp)
        groups_by_code[g["code"]] = grp
    session.flush()

    for c in reagents_data["chemicals"]:
        # Validate every seeded CAS number with the Mod-10 check-digit algorithm
        normalized_cas = validate_cas(c["cas_number"])
        existing = session.execute(
            select(Chemical).where(Chemical.cas_number == normalized_cas)
        ).scalar_one_or_none()
        if existing is not None:
            continue

        chem = Chemical(
            cas_number=normalized_cas,
            name=c["name"],
            formula=c.get("formula", ""),
            phase=c.get("phase", "liquid"),
            required_cabinets=c.get("required_cabinets", []),
            ghs_codes=c.get("ghs_codes", []),
            notes=c.get("notes", ""),
            is_verified=bool(c.get("reactivity_groups")),
            reactivity_groups=[groups_by_code[code] for code in c.get("reactivity_groups", [])],
        )
        session.add(chem)
        session.flush()

        seen_norm: set[str] = set()
        for raw_alias in [chem.name, chem.formula, *c.get("aliases", [])]:
            cleaned = raw_alias.strip()
            norm = " ".join(cleaned.lower().split())
            if cleaned and norm not in seen_norm:
                seen_norm.add(norm)
                session.add(
                    ChemicalAlias(
                        chemical_id=chem.id,
                        alias=cleaned,
                        alias_normalized=norm,
                    )
                )
    session.flush()

    for r in rules_data["group_rules"]:
        a, b = canonical_pair(r["group_a"], r["group_b"])
        exists = session.execute(
            select(GroupRuleModel).where(
                GroupRuleModel.rule_version_id == rule_version.id,
                GroupRuleModel.group_a_code == a,
                GroupRuleModel.group_b_code == b,
            )
        ).scalar_one_or_none()
        if exists is None:
            session.add(
                GroupRuleModel(
                    rule_version_id=rule_version.id,
                    group_a_code=a,
                    group_b_code=b,
                    severity=r["severity"],
                    scope=r.get("scope", "SAME_SHELF"),
                    hazard_summary=r["hazard_summary"],
                    reaction_detail=r["reaction_detail"],
                    mitigation=r["mitigation"],
                    citation=r["citation"],
                )
            )

    for o in rules_data["pair_overrides"]:
        ca, cb = canonical_pair(validate_cas(o["cas_a"]), validate_cas(o["cas_b"]))
        exists = session.execute(
            select(PairOverrideModel).where(
                PairOverrideModel.rule_version_id == rule_version.id,
                PairOverrideModel.cas_a == ca,
                PairOverrideModel.cas_b == cb,
            )
        ).scalar_one_or_none()
        if exists is None:
            session.add(
                PairOverrideModel(
                    rule_version_id=rule_version.id,
                    cas_a=ca,
                    cas_b=cb,
                    severity=o["severity"],
                    scope=o.get("scope", "SAME_SHELF"),
                    hazard_summary=o["hazard_summary"],
                    reaction_detail=o["reaction_detail"],
                    mitigation=o["mitigation"],
                    citation=o["citation"],
                )
            )

    for z in zones_data["storage_zones"]:
        zone = session.execute(
            select(StorageZone).where(
                StorageZone.tenant_id == tenant.id,
                StorageZone.code == z["code"],
            )
        ).scalar_one_or_none()
        if zone is None:
            zone = StorageZone(
                tenant_id=tenant.id,
                code=z["code"],
                name=z["name"],
                building=z.get("building", "Science Block"),
                room=z.get("room", "Chem Store 101"),
                cabinet=z["cabinet"],
                shelf=z["shelf"],
                cabinet_type=z["cabinet_type"],
                capacity_items=z["capacity_items"],
                allowed_phases=z.get("allowed_phases", ["solid", "liquid"]),
            )
            session.add(zone)
    session.flush()

    return tenant, rule_version, rules_data, zones_data


def _seed_initial_inventory(
    session: Session,
    tenant: Tenant,
    rule_version: RuleVersion,
    rules_data: dict[str, Any],
    zones_data: dict[str, Any],
) -> None:
    existing_count = len(
        session.execute(
            select(InventoryItem.id).where(InventoryItem.tenant_id == tenant.id)
        ).scalars().all()
    )
    if existing_count > 0:
        return

    zones = {
        z.code: z
        for z in session.execute(
            select(StorageZone).where(StorageZone.tenant_id == tenant.id)
        ).scalars().all()
    }
    chemicals = {c.cas_number: c for c in session.execute(select(Chemical)).scalars().all()}

    items = zones_data["initial_inventory"]
    for item in items:
        session.add(
            InventoryItem(
                tenant_id=tenant.id,
                zone_id=zones[item["zone_code"]].id,
                chemical_id=chemicals[item["cas_number"]].id,
                container_label=item["container_label"],
                quantity=item["quantity"],
                unit=item["unit"],
                concentration_pct=item.get("concentration_pct"),
                placed_by="seed-system",
            )
        )

    session.add(
        AuditLog(
            tenant_id=tenant.id,
            action="SEED_INIT",
            actor="system",
            chemical_input="Initial laboratory inventory",
            resolved_cas=None,
            target_zone_code="ALL",
            verdict="ALLOW",
            rule_version=rule_version.version,
            summary=(
                f"Loaded {len(items)} containers across "
                f"{len(zones_data['storage_zones'])} zones from data/*.json."
            ),
            details={
                "rule_count": len(rules_data["group_rules"]),
                "override_count": len(rules_data["pair_overrides"]),
            },
        )
    )


def seed_database(session: Session) -> None:
    """Idempotently populate reference data and initial demo inventory from data/*.json."""
    tenant, rv, rules_data, zones_data = _seed_reference_data(session)
    _seed_initial_inventory(session, tenant, rv, rules_data, zones_data)
    session.commit()


def reset_demo_data(session: Session) -> None:
    """Restore inventory and audit logs to the clean class-demo baseline."""
    tenant, rv, rules_data, zones_data = _seed_reference_data(session)
    session.execute(delete(InventoryItem).where(InventoryItem.tenant_id == tenant.id))
    session.execute(delete(AuditLog).where(AuditLog.tenant_id == tenant.id))
    session.flush()
    _seed_initial_inventory(session, tenant, rv, rules_data, zones_data)
    session.commit()
