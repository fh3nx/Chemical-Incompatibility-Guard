"""Pure deterministic chemical compatibility engine.

Design principles:
    1. Zero I/O: no SQLAlchemy, no FastAPI, no network calls. Easy to test,
       audit, and reuse in CLIs, APIs, mobile sync jobs, or batch scanners.
    2. Canonical symmetric pairs: (A, B) and (B, A) map to the exact same key
       using `canonical_pair(a, b)`. Duplicate/contradictory entries cannot hide.
    3. Multi-group evaluation: chemicals carry a frozenset of reactivity groups
       (e.g., Nitric Acid is BOTH STRONG_ACID and OXIDIZER). Checking the
       distinct active groups on a shelf takes O(|G_new| * |G_zone|) steps —
       essentially constant time even when a shelf holds thousands of bottles.
    4. Two-layer rules: broad Group-vs-Group rules PLUS specific CAS-vs-CAS
       overrides (which can either add stricter blocks like HNO3 + HCl -> Aqua
       Regia, or explicitly ALLOW a safe exception inside a broad group).
    5. Fail-closed safety: if a chemical has no assigned reactivity groups,
       it returns MANUAL_REVIEW instead of falsely declaring SAFE.
    6. Full explainability: every finding includes exact culprit chemicals,
       rule ID, severity, scope, reaction detail, mitigation, and citation.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from chem_guard.domain.types import (
    CabinetType,
    Phase,
    Scope,
    Severity,
    Verdict,
    scope_applies,
)


def canonical_pair(a: str, b: str) -> tuple[str, str]:
    """Return a sorted 2-tuple so (A, B) and (B, A) always produce the same key."""
    return (a, b) if a <= b else (b, a)


@dataclass(frozen=True)
class ChemicalProfile:
    """Immutable snapshot of a chemical used by the rule engine."""

    id: int
    cas_number: str
    name: str
    formula: str
    phase: Phase
    reactivity_groups: frozenset[str]
    required_cabinets: frozenset[CabinetType] = field(default_factory=frozenset)


@dataclass(frozen=True)
class GroupRule:
    """Incompatibility rule between two reactivity groups (may be identical for self-reactivity)."""

    id: int
    group_a: str
    group_b: str
    severity: Severity
    scope: Scope
    hazard_summary: str
    reaction_detail: str
    mitigation: str
    citation: str

    @property
    def pair_key(self) -> tuple[str, str]:
        return canonical_pair(self.group_a, self.group_b)


@dataclass(frozen=True)
class PairOverride:
    """Specific CAS-to-CAS override rule.

    If severity is ALLOW, it exempts that exact chemical pair from a broad
    GroupRule conflict (documented exception). If severity is CAUTION, BLOCK,
    or MANUAL_REVIEW, it enforces a stricter chemical-specific rule.
    """

    id: int
    cas_a: str
    cas_b: str
    severity: Severity
    scope: Scope
    hazard_summary: str
    reaction_detail: str
    mitigation: str
    citation: str

    @property
    def pair_key(self) -> tuple[str, str]:
        return canonical_pair(self.cas_a, self.cas_b)


@dataclass(frozen=True)
class ZoneSnapshot:
    """Read-only snapshot of a storage shelf/zone and its current contents.

    `distinct_chemicals` holds one ChemicalProfile per unique chemical currently
    stored in this zone, and `group_to_chemicals` maps each active reactivity
    group code to the sorted names of chemicals holding that group.
    """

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
    allowed_phases: frozenset[Phase]
    distinct_chemicals: tuple[ChemicalProfile, ...]
    active_groups: frozenset[str]
    group_to_chemicals: dict[str, tuple[str, ...]]
    # Distinct chemicals stored on sibling shelves inside the SAME physical cabinet
    cabinet_neighbor_chemicals: tuple[ChemicalProfile, ...] = ()
    # Distinct chemicals stored in other cabinets inside the SAME physical room
    room_neighbor_chemicals: tuple[ChemicalProfile, ...] = ()

    @classmethod
    def from_chemicals(
        cls,
        *,
        id: int,
        code: str,
        name: str,
        building: str,
        room: str,
        cabinet: str,
        shelf: str,
        cabinet_type: CabinetType,
        capacity_items: int,
        current_items: int,
        chemicals: list[ChemicalProfile],
        allowed_phases: frozenset[Phase] | None = None,
        cabinet_neighbor_chemicals: list[ChemicalProfile] | None = None,
        room_neighbor_chemicals: list[ChemicalProfile] | None = None,
    ) -> ZoneSnapshot:
        """Build a deduplicated snapshot with pre-aggregated group indexes."""
        by_cas: dict[str, ChemicalProfile] = {}
        group_map: dict[str, set[str]] = {}
        for chem in chemicals:
            by_cas[chem.cas_number] = chem
            for group in chem.reactivity_groups:
                group_map.setdefault(group, set()).add(chem.name)

        neighbors_by_cas: dict[str, ChemicalProfile] = {}
        for chem in cabinet_neighbor_chemicals or []:
            neighbors_by_cas[chem.cas_number] = chem

        room_by_cas: dict[str, ChemicalProfile] = {}
        for chem in room_neighbor_chemicals or []:
            room_by_cas[chem.cas_number] = chem

        return cls(
            id=id,
            code=code,
            name=name,
            building=building,
            room=room,
            cabinet=cabinet,
            shelf=shelf,
            cabinet_type=cabinet_type,
            capacity_items=capacity_items,
            current_items=current_items,
            allowed_phases=allowed_phases or frozenset({Phase.SOLID, Phase.LIQUID}),
            distinct_chemicals=tuple(sorted(by_cas.values(), key=lambda c: c.name)),
            active_groups=frozenset(group_map.keys()),
            group_to_chemicals={
                g: tuple(sorted(names)) for g, names in group_map.items()
            },
            cabinet_neighbor_chemicals=tuple(
                sorted(neighbors_by_cas.values(), key=lambda c: c.name)
            ),
            room_neighbor_chemicals=tuple(
                sorted(room_by_cas.values(), key=lambda c: c.name)
            ),
        )


@dataclass(frozen=True)
class ConflictFinding:
    """Single explainable reason why a placement was blocked, cautioned, or held for review."""

    rule_kind: str          # GROUP_RULE | CAS_OVERRIDE | CABINET_POLICY | PHASE_POLICY | CAPACITY | FAIL_CLOSED
    rule_id: str
    severity: Severity
    scope: Scope
    trigger_a: str
    trigger_b: str
    existing_chemicals: tuple[str, ...]
    hazard_summary: str
    reaction_detail: str
    mitigation: str
    citation: str


@dataclass(frozen=True)
class EvaluationResult:
    """Structured output from evaluating one chemical against one storage zone."""

    verdict: Verdict
    zone_id: int
    zone_code: str
    zone_name: str
    findings: tuple[ConflictFinding, ...]
    checks_performed: int
    rule_version: str
    is_compatible_cabinet: bool
    has_capacity: bool
    exemptions_applied: tuple[str, ...] = ()


@dataclass(frozen=True)
class ZoneRecommendation:
    """Candidate alternative storage zone ranked for safe placement."""

    zone_id: int
    zone_code: str
    zone_name: str
    cabinet_type: CabinetType
    verdict: Verdict
    score: int
    reasons: tuple[str, ...]
    remaining_capacity: int
    caution_count: int


class CompatibilityEngine:
    """Deterministic compatibility checker backed by indexed canonical maps."""

    def __init__(
        self,
        group_rules: list[GroupRule],
        pair_overrides: list[PairOverride],
        rule_version: str = "1.0.0",
    ) -> None:
        self.rule_version = rule_version
        self._group_rules: dict[tuple[str, str], GroupRule] = {}
        self._pair_overrides: dict[tuple[str, str], PairOverride] = {}

        for rule in group_rules:
            self._group_rules[rule.pair_key] = rule
        for override in pair_overrides:
            self._pair_overrides[override.pair_key] = override

    def _has_allow_override(
        self, incoming_cas: str, existing_cas: str, check_level: Scope
    ) -> PairOverride | None:
        override = self._pair_overrides.get(canonical_pair(incoming_cas, existing_cas))
        if (
            override
            and override.severity == Severity.ALLOW
            and scope_applies(override.scope, check_level)
        ):
            return override
        return None

    def _check_against_chemicals(
        self,
        incoming: ChemicalProfile,
        existing_chemicals: tuple[ChemicalProfile, ...],
        check_level: Scope,
        findings: list[ConflictFinding],
        exemptions: list[str],
    ) -> int:
        """Compare `incoming` against a set of distinct chemicals at `check_level`.

        Returns the number of rule-pair checks performed.
        """
        checks = 0
        if not existing_chemicals:
            return checks

        # Build fast lookup: group -> distinct ChemicalProfile objects holding that group
        group_to_profiles: dict[str, list[ChemicalProfile]] = {}
        for chem in existing_chemicals:
            for group in chem.reactivity_groups:
                group_to_profiles.setdefault(group, []).append(chem)

        # Layer 1: Group-vs-Group checks — O(|G_new| * |G_zone|)
        for new_group in sorted(incoming.reactivity_groups):
            for existing_group in sorted(group_to_profiles.keys()):
                checks += 1
                key = canonical_pair(new_group, existing_group)
                rule = self._group_rules.get(key)
                if not rule or not scope_applies(rule.scope, check_level):
                    continue

                # Check if every existing culprit is explicitly exempted by a CAS ALLOW override
                non_exempt_names: list[str] = []
                for culprit in group_to_profiles[existing_group]:
                    allow_override = self._has_allow_override(
                        incoming.cas_number, culprit.cas_number, check_level
                    )
                    if allow_override:
                        exemptions.append(
                            f"Exempted {incoming.name} + {culprit.name} via CAS override "
                            f"#{allow_override.id}: {allow_override.hazard_summary}"
                        )
                    else:
                        non_exempt_names.append(culprit.name)

                if non_exempt_names:
                    findings.append(
                        ConflictFinding(
                            rule_kind="GROUP_RULE",
                            rule_id=f"GR-{rule.id:03d}",
                            severity=rule.severity,
                            scope=rule.scope,
                            trigger_a=new_group,
                            trigger_b=existing_group,
                            existing_chemicals=tuple(sorted(set(non_exempt_names))),
                            hazard_summary=rule.hazard_summary,
                            reaction_detail=rule.reaction_detail,
                            mitigation=rule.mitigation,
                            citation=rule.citation,
                        )
                    )

        # Layer 2: Specific CAS-vs-CAS overrides (stricter hazards or exceptions)
        for existing in existing_chemicals:
            checks += 1
            override = self._pair_overrides.get(
                canonical_pair(incoming.cas_number, existing.cas_number)
            )
            if not override:
                continue
            if override.severity == Severity.ALLOW:
                continue
            if not scope_applies(override.scope, check_level):
                continue

            findings.append(
                ConflictFinding(
                    rule_kind="CAS_OVERRIDE",
                    rule_id=f"CO-{override.id:03d}",
                    severity=override.severity,
                    scope=override.scope,
                    trigger_a=f"{incoming.name} ({incoming.cas_number})",
                    trigger_b=f"{existing.name} ({existing.cas_number})",
                    existing_chemicals=(existing.name,),
                    hazard_summary=override.hazard_summary,
                    reaction_detail=override.reaction_detail,
                    mitigation=override.mitigation,
                    citation=override.citation,
                )
            )

        return checks

    def evaluate_placement(
        self,
        incoming: ChemicalProfile,
        zone: ZoneSnapshot,
    ) -> EvaluationResult:
        """Evaluate whether `incoming` can safely be placed into `zone`."""
        findings: list[ConflictFinding] = []
        exemptions: list[str] = []
        checks = 0

        # 1. Fail-closed check: never call an unclassified chemical SAFE
        if not incoming.reactivity_groups:
            findings.append(
                ConflictFinding(
                    rule_kind="FAIL_CLOSED",
                    rule_id="FC-001",
                    severity=Severity.MANUAL_REVIEW,
                    scope=Scope.SAME_SHELF,
                    trigger_a=incoming.name,
                    trigger_b="UNCLASSIFIED",
                    existing_chemicals=(),
                    hazard_summary="Chemical has no assigned reactivity groups",
                    reaction_detail=(
                        "Safety policy fails closed: unclassified chemicals cannot "
                        "be approved automatically because hidden hazards would go unchecked."
                    ),
                    mitigation="Request EHS officer review and assign SDS-backed reactivity groups.",
                    citation="OSHA 29 CFR 1910.1450 (Fail-Closed Policy)",
                )
            )

        # 2. Cabinet suitability check
        is_compatible_cabinet = True
        if incoming.required_cabinets and zone.cabinet_type not in incoming.required_cabinets:
            is_compatible_cabinet = False
            allowed = ", ".join(sorted(c.value for c in incoming.required_cabinets))
            findings.append(
                ConflictFinding(
                    rule_kind="CABINET_POLICY",
                    rule_id="CP-001",
                    severity=Severity.BLOCK,
                    scope=Scope.SAME_CABINET,
                    trigger_a=incoming.name,
                    trigger_b=f"{zone.cabinet_type.value} cabinet",
                    existing_chemicals=(),
                    hazard_summary=f"Wrong cabinet class (requires: {allowed})",
                    reaction_detail=(
                        f"{incoming.name} requires dedicated storage type [{allowed}], "
                        f"but {zone.code} is classified as {zone.cabinet_type.value}."
                    ),
                    mitigation=f"Route to a {allowed} cabinet/zone.",
                    citation="OSHA / NFPA Flammable & Corrosive Storage Guidance",
                )
            )

        # 3. Physical phase policy
        if incoming.phase not in zone.allowed_phases:
            allowed_phases = ", ".join(sorted(p.value for p in zone.allowed_phases))
            findings.append(
                ConflictFinding(
                    rule_kind="PHASE_POLICY",
                    rule_id="PP-001",
                    severity=Severity.BLOCK,
                    scope=Scope.SAME_SHELF,
                    trigger_a=f"phase={incoming.phase.value}",
                    trigger_b=f"allowed={allowed_phases}",
                    existing_chemicals=(),
                    hazard_summary="Storage zone does not support this physical phase",
                    reaction_detail=(
                        f"{incoming.name} is a {incoming.phase.value}, while {zone.code} "
                        f"only permits: {allowed_phases}."
                    ),
                    mitigation="Select a storage zone rated for this physical state.",
                    citation="OSHA Compressed Gas & Storage Standards",
                )
            )

        # 4. Capacity check
        has_capacity = zone.current_items < zone.capacity_items
        if not has_capacity:
            findings.append(
                ConflictFinding(
                    rule_kind="CAPACITY",
                    rule_id="CAP-001",
                    severity=Severity.BLOCK,
                    scope=Scope.SAME_SHELF,
                    trigger_a=f"count={zone.current_items}",
                    trigger_b=f"limit={zone.capacity_items}",
                    existing_chemicals=(),
                    hazard_summary="Storage zone is at full capacity",
                    reaction_detail=(
                        f"{zone.code} holds {zone.current_items}/{zone.capacity_items} items. "
                        "Overcrowding increases spill and breakage risk."
                    ),
                    mitigation="Choose an alternative compatible zone with free capacity.",
                    citation="Laboratory Housekeeping Best Practices",
                )
            )

        # 5. Compatibility checks against items on the SAME SHELF
        checks += self._check_against_chemicals(
            incoming=incoming,
            existing_chemicals=zone.distinct_chemicals,
            check_level=Scope.SAME_SHELF,
            findings=findings,
            exemptions=exemptions,
        )

        # 6. Compatibility checks against sibling shelves in the SAME CABINET
        if zone.cabinet_neighbor_chemicals:
            checks += self._check_against_chemicals(
                incoming=incoming,
                existing_chemicals=zone.cabinet_neighbor_chemicals,
                check_level=Scope.SAME_CABINET,
                findings=findings,
                exemptions=exemptions,
            )

        # 7. Compatibility checks against other cabinets in the SAME ROOM
        if zone.room_neighbor_chemicals:
            checks += self._check_against_chemicals(
                incoming=incoming,
                existing_chemicals=zone.room_neighbor_chemicals,
                check_level=Scope.SAME_ROOM,
                findings=findings,
                exemptions=exemptions,
            )

        # 8. Deduplicate identical findings (same rule_id + sorted existing chemicals)
        seen: set[tuple[str, tuple[str, ...]]] = set()
        unique_findings: list[ConflictFinding] = []
        for finding in findings:
            dedup_key = (finding.rule_id, finding.existing_chemicals)
            if dedup_key not in seen:
                seen.add(dedup_key)
                unique_findings.append(finding)

        # 8. Aggregate verdict — strictest severity wins
        severities = {f.severity for f in unique_findings}
        if Severity.BLOCK in severities:
            verdict = Verdict.BLOCK
        elif Severity.MANUAL_REVIEW in severities:
            verdict = Verdict.MANUAL_REVIEW
        elif Severity.CAUTION in severities:
            verdict = Verdict.CAUTION
        else:
            verdict = Verdict.ALLOW

        return EvaluationResult(
            verdict=verdict,
            zone_id=zone.id,
            zone_code=zone.code,
            zone_name=zone.name,
            findings=tuple(unique_findings),
            checks_performed=checks,
            rule_version=self.rule_version,
            is_compatible_cabinet=is_compatible_cabinet,
            has_capacity=has_capacity,
            exemptions_applied=tuple(sorted(set(exemptions))),
        )

    def recommend_zones(
        self,
        incoming: ChemicalProfile,
        candidate_zones: list[ZoneSnapshot],
        exclude_zone_id: int | None = None,
        limit: int = 3,
    ) -> list[ZoneRecommendation]:
        """Rank safe alternative zones using deterministic scoring.

        Scoring rules (higher is better):
            - Only zones returning ALLOW or CAUTION are eligible.
            - +100 for verdict == ALLOW (vs +40 for CAUTION)
            - +40 if cabinet_type explicitly matches incoming.required_cabinets
            - +20 per overlapping reactivity group (encourages compatible clustering)
            - +2 per remaining capacity slot (up to +20)
            - -15 per CAUTION finding
        """
        recommendations: list[ZoneRecommendation] = []
        for zone in candidate_zones:
            if exclude_zone_id is not None and zone.id == exclude_zone_id:
                continue

            result = self.evaluate_placement(incoming, zone)
            if result.verdict not in {Verdict.ALLOW, Verdict.CAUTION}:
                continue

            remaining = max(0, zone.capacity_items - zone.current_items)
            caution_count = sum(
                1 for f in result.findings if f.severity == Severity.CAUTION
            )
            overlap_groups = incoming.reactivity_groups & zone.active_groups

            score = 0
            reasons: list[str] = []

            if result.verdict == Verdict.ALLOW:
                score += 100
                reasons.append("Zero reactivity conflicts")
            else:
                score += 40
                score -= caution_count * 15
                reasons.append(f"{caution_count} caution control(s) required")

            if zone.cabinet_type in incoming.required_cabinets:
                score += 40
                reasons.append(f"Dedicated {zone.cabinet_type.value} cabinet")

            if overlap_groups:
                score += len(overlap_groups) * 20
                joined = ", ".join(sorted(overlap_groups))
                reasons.append(f"Compatible clustering ({joined})")
            elif zone.current_items == 0:
                score += 10
                reasons.append("Clean empty zone (isolated)")

            score += min(remaining, 10) * 2
            reasons.append(f"{remaining} slot(s) free")

            recommendations.append(
                ZoneRecommendation(
                    zone_id=zone.id,
                    zone_code=zone.code,
                    zone_name=zone.name,
                    cabinet_type=zone.cabinet_type,
                    verdict=result.verdict,
                    score=score,
                    reasons=tuple(reasons),
                    remaining_capacity=remaining,
                    caution_count=caution_count,
                )
            )

        recommendations.sort(key=lambda r: (-r.score, r.zone_code))
        return recommendations[:limit]
