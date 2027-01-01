"""Strict Pydantic v2 request and response schemas."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from chem_guard.domain.types import CabinetType, Phase, Scope, Severity, Verdict


class CasValidateResponse(BaseModel):
    cas_input: str
    valid: bool
    normalized_cas: str | None = None
    error: str | None = None
    explanation: str


class ReactivityGroupOut(BaseModel):
    code: str
    name: str
    description: str
    color_hex: str


class ChemicalOut(BaseModel):
    id: int
    cas_number: str
    name: str
    formula: str
    phase: Phase
    reactivity_groups: list[str]
    required_cabinets: list[CabinetType]
    ghs_codes: list[str]
    aliases: list[str]
    notes: str
    is_verified: bool


class ChemicalCreateRequest(BaseModel):
    cas_number: str = Field(..., min_length=5, max_length=16, examples=["67-63-0"])
    name: str = Field(..., min_length=2, max_length=160, examples=["Isopropanol"])
    formula: str = Field("", max_length=64, examples=["C3H8O"])
    phase: Phase = Phase.LIQUID
    reactivity_groups: list[str] = Field(
        default_factory=list,
        description="Leave empty only to test fail-closed MANUAL_REVIEW handling.",
    )
    required_cabinets: list[CabinetType] = Field(default_factory=list)
    ghs_codes: list[str] = Field(default_factory=list)
    aliases: list[str] = Field(default_factory=list)
    notes: str = ""


class InventoryItemOut(BaseModel):
    id: int
    container_label: str
    quantity: float
    unit: str
    concentration_pct: float | None
    placed_by: str
    placed_at: datetime
    chemical: ChemicalOut


class ZoneOut(BaseModel):
    id: int
    code: str
    name: str
    building: str
    room: str
    cabinet: str
    shelf: str
    cabinet_type: CabinetType
    capacity_items: int
    current_items: int
    remaining_capacity: int
    allowed_phases: list[Phase]
    active_groups: list[str]
    items: list[InventoryItemOut]


class ZoneCreateRequest(BaseModel):
    code: str = Field(..., min_length=2, max_length=48, examples=["CAB-A-S2"])
    name: str = Field(..., min_length=2, max_length=160)
    building: str = "Science Block"
    room: str = "Chem Store 101"
    cabinet: str = Field(..., min_length=2, max_length=64, examples=["CAB-A"])
    shelf: str = Field(..., min_length=1, max_length=32, examples=["S2"])
    cabinet_type: CabinetType
    capacity_items: int = Field(8, ge=1, le=500)
    allowed_phases: list[Phase] = Field(default_factory=lambda: [Phase.SOLID, Phase.LIQUID])


class FindingOut(BaseModel):
    rule_kind: str
    rule_id: str
    severity: Severity
    scope: Scope
    trigger_a: str
    trigger_b: str
    existing_chemicals: list[str]
    hazard_summary: str
    reaction_detail: str
    mitigation: str
    citation: str


class ZoneRecommendationOut(BaseModel):
    zone_id: int
    zone_code: str
    zone_name: str
    cabinet_type: CabinetType
    verdict: Verdict
    score: int
    reasons: list[str]
    remaining_capacity: int
    caution_count: int


class PlacementCheckRequest(BaseModel):
    chemical_query: str = Field(..., min_length=1, max_length=160, examples=["Nitric Acid"])
    zone_code: str = Field(..., min_length=1, max_length=48, examples=["CAB-A-S1"])
    actor: str = Field("demo-user", max_length=80)


class PlacementStoreRequest(PlacementCheckRequest):
    container_label: str = Field("", max_length=64)
    quantity: float = Field(1.0, gt=0)
    unit: str = Field("L", min_length=1, max_length=16)
    concentration_pct: float | None = Field(None, gt=0, le=100)
    acknowledge_caution: bool = False


class PlacementMoveRequest(BaseModel):
    target_zone_code: str = Field(..., min_length=1, max_length=48)
    acknowledge_caution: bool = False
    actor: str = Field("demo-user", max_length=80)


class ResolutionOut(BaseModel):
    query: str
    matched: bool
    matched_by: str | None
    cas_error: str | None
    suggestions: list[str]
    chemical: ChemicalOut | None


class PlacementResponse(BaseModel):
    verdict: Verdict
    rule_version: str
    zone_id: int
    zone_code: str
    zone_name: str
    is_compatible_cabinet: bool
    has_capacity: bool
    checks_performed: int
    resolution: ResolutionOut
    findings: list[FindingOut]
    exemptions_applied: list[str]
    recommendations: list[ZoneRecommendationOut]
    stored_item_id: int | None = None
    container_label: str | None = None


class GroupRuleOut(BaseModel):
    id: int
    group_a: str
    group_b: str
    severity: Severity
    scope: Scope
    hazard_summary: str
    reaction_detail: str
    mitigation: str
    citation: str


class PairOverrideOut(BaseModel):
    id: int
    cas_a: str
    cas_b: str
    chemical_a_name: str | None
    chemical_b_name: str | None
    severity: Severity
    scope: Scope
    hazard_summary: str
    reaction_detail: str
    mitigation: str
    citation: str


class AuditLogOut(BaseModel):
    id: int
    action: str
    actor: str
    chemical_input: str
    resolved_cas: str | None
    target_zone_code: str | None
    verdict: str
    rule_version: str
    summary: str
    details: dict
    created_at: datetime
