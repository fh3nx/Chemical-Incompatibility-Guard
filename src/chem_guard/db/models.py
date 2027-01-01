"""Normalized, multi-tenant, PostgreSQL-compatible database schema.

Key structural guarantees:
    1. Many-to-many chemical <-> reactivity_group mapping (no single-group bug).
    2. Database CHECK constraints enforce canonical sorted pairs:
       group_a_code <= group_b_code and cas_a <= cas_b.
    3. Multi-tenant scoping via `tenant_id` on zones, inventory, and audit logs.
    4. Versioned rule sets (`rule_versions`) so future updates never overwrite history.
    5. Append-only `audit_logs` capturing every safety decision.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Table,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from chem_guard.db.session import Base


def _utc_now() -> datetime:
    return datetime.now(UTC)


chemical_reactivity_groups = Table(
    "chemical_reactivity_groups",
    Base.metadata,
    Column(
        "chemical_id",
        Integer,
        ForeignKey("chemicals.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "reactivity_group_code",
        String(48),
        ForeignKey("reactivity_groups.code", ondelete="RESTRICT"),
        primary_key=True,
    ),
)


class Tenant(Base):
    __tablename__ = "tenants"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    slug: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, nullable=False
    )

    zones: Mapped[list[StorageZone]] = relationship(back_populates="tenant")


class RuleVersion(Base):
    __tablename__ = "rule_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    version: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, nullable=False
    )


class ReactivityGroup(Base):
    __tablename__ = "reactivity_groups"

    code: Mapped[str] = mapped_column(String(48), primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    color_hex: Mapped[str] = mapped_column(String(16), nullable=False, default="#64748b")


class Chemical(Base):
    __tablename__ = "chemicals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    cas_number: Mapped[str] = mapped_column(String(16), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False, index=True)
    formula: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    phase: Mapped[str] = mapped_column(String(16), nullable=False, default="liquid")
    required_cabinets: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    ghs_codes: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    is_verified: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, nullable=False
    )

    reactivity_groups: Mapped[list[ReactivityGroup]] = relationship(
        secondary=chemical_reactivity_groups, lazy="selectin"
    )
    aliases: Mapped[list[ChemicalAlias]] = relationship(
        back_populates="chemical",
        cascade="all, delete-orphan",
        lazy="selectin",
    )


class ChemicalAlias(Base):
    __tablename__ = "chemical_aliases"
    __table_args__ = (
        UniqueConstraint("alias_normalized", name="uq_chemical_alias_normalized"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    chemical_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("chemicals.id", ondelete="CASCADE"), nullable=False, index=True
    )
    alias: Mapped[str] = mapped_column(String(160), nullable=False)
    alias_normalized: Mapped[str] = mapped_column(String(160), nullable=False, index=True)

    chemical: Mapped[Chemical] = relationship(back_populates="aliases")


class GroupRuleModel(Base):
    __tablename__ = "group_rules"
    __table_args__ = (
        CheckConstraint("group_a_code <= group_b_code", name="ck_group_pair_canonical"),
        UniqueConstraint(
            "rule_version_id",
            "group_a_code",
            "group_b_code",
            name="uq_group_rule_pair_version",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    rule_version_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("rule_versions.id", ondelete="CASCADE"), nullable=False
    )
    group_a_code: Mapped[str] = mapped_column(
        String(48), ForeignKey("reactivity_groups.code", ondelete="RESTRICT"), nullable=False
    )
    group_b_code: Mapped[str] = mapped_column(
        String(48), ForeignKey("reactivity_groups.code", ondelete="RESTRICT"), nullable=False
    )
    severity: Mapped[str] = mapped_column(String(24), nullable=False)
    scope: Mapped[str] = mapped_column(String(24), nullable=False, default="SAME_SHELF")
    hazard_summary: Mapped[str] = mapped_column(String(200), nullable=False)
    reaction_detail: Mapped[str] = mapped_column(Text, nullable=False)
    mitigation: Mapped[str] = mapped_column(Text, nullable=False)
    citation: Mapped[str] = mapped_column(String(240), nullable=False)


class PairOverrideModel(Base):
    __tablename__ = "pair_overrides"
    __table_args__ = (
        CheckConstraint("cas_a <= cas_b", name="ck_cas_pair_canonical"),
        UniqueConstraint(
            "rule_version_id",
            "cas_a",
            "cas_b",
            name="uq_cas_override_pair_version",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    rule_version_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("rule_versions.id", ondelete="CASCADE"), nullable=False
    )
    cas_a: Mapped[str] = mapped_column(String(16), nullable=False)
    cas_b: Mapped[str] = mapped_column(String(16), nullable=False)
    severity: Mapped[str] = mapped_column(String(24), nullable=False)
    scope: Mapped[str] = mapped_column(String(24), nullable=False, default="SAME_SHELF")
    hazard_summary: Mapped[str] = mapped_column(String(200), nullable=False)
    reaction_detail: Mapped[str] = mapped_column(Text, nullable=False)
    mitigation: Mapped[str] = mapped_column(Text, nullable=False)
    citation: Mapped[str] = mapped_column(String(240), nullable=False)


class StorageZone(Base):
    __tablename__ = "storage_zones"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_zone_tenant_code"),
        CheckConstraint("capacity_items >= 1", name="ck_zone_capacity_positive"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    code: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    building: Mapped[str] = mapped_column(String(80), nullable=False, default="Science Block")
    room: Mapped[str] = mapped_column(String(80), nullable=False, default="Chem Store 101")
    cabinet: Mapped[str] = mapped_column(String(64), nullable=False)
    shelf: Mapped[str] = mapped_column(String(32), nullable=False)
    cabinet_type: Mapped[str] = mapped_column(String(32), nullable=False)
    capacity_items: Mapped[int] = mapped_column(Integer, nullable=False, default=8)
    allowed_phases: Mapped[list[str]] = mapped_column(
        JSON, nullable=False, default=lambda: ["solid", "liquid"]
    )

    tenant: Mapped[Tenant] = relationship(back_populates="zones")
    inventory_items: Mapped[list[InventoryItem]] = relationship(
        back_populates="zone",
        cascade="all, delete-orphan",
        lazy="selectin",
    )


class InventoryItem(Base):
    __tablename__ = "inventory_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    zone_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("storage_zones.id", ondelete="CASCADE"), nullable=False, index=True
    )
    chemical_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("chemicals.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    container_label: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    quantity: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    unit: Mapped[str] = mapped_column(String(16), nullable=False, default="L")
    concentration_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    placed_by: Mapped[str] = mapped_column(String(80), nullable=False, default="lab-staff")
    placed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, nullable=False
    )

    zone: Mapped[StorageZone] = relationship(back_populates="inventory_items")
    chemical: Mapped[Chemical] = relationship(lazy="selectin")


class AuditLog(Base):
    """Append-only safety ledger capturing checks, stores, blocks, moves, and removals."""

    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    actor: Mapped[str] = mapped_column(String(80), nullable=False, default="demo-user")
    chemical_input: Mapped[str] = mapped_column(String(160), nullable=False)
    resolved_cas: Mapped[str | None] = mapped_column(String(16), nullable=True)
    target_zone_code: Mapped[str | None] = mapped_column(String(48), nullable=True)
    verdict: Mapped[str] = mapped_column(String(24), nullable=False)
    rule_version: Mapped[str] = mapped_column(String(32), nullable=False)
    summary: Mapped[str] = mapped_column(String(300), nullable=False)
    details: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, nullable=False, index=True
    )
