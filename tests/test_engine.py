"""Unit tests for the pure deterministic compatibility engine."""

from chem_guard.domain.engine import (
    ChemicalProfile,
    CompatibilityEngine,
    GroupRule,
    PairOverride,
    ZoneSnapshot,
    canonical_pair,
)
from chem_guard.domain.types import CabinetType, Phase, Scope, Severity, Verdict


def _make_engine() -> CompatibilityEngine:
    return CompatibilityEngine(
        group_rules=[
            GroupRule(
                id=1, group_a="OXIDIZER", group_b="FLAMMABLE",
                severity=Severity.BLOCK, scope=Scope.SAME_CABINET,
                hazard_summary="Severe fire / explosion risk",
                reaction_detail="Oxidizer accelerates flammable ignition.",
                mitigation="Separate cabinets.", citation="NOAA CAMEO",
            ),
            GroupRule(
                id=2, group_a="STRONG_ACID", group_b="STRONG_BASE",
                severity=Severity.BLOCK, scope=Scope.SAME_CABINET,
                hazard_summary="Violent exothermic neutralization",
                reaction_detail="Heat and splatter.",
                mitigation="Separate cabinets.", citation="OSHA",
            ),
            GroupRule(
                id=3, group_a="DEHYDRATING_AGENT", group_b="AQUEOUS_SOLUTION",
                severity=Severity.CAUTION, scope=Scope.SAME_SHELF,
                hazard_summary="Heat of dilution",
                reaction_detail="Splatter risk.",
                mitigation="Use spill trays.", citation="GHS",
            ),
            GroupRule(
                id=4, group_a="CYANIDE", group_b="STRONG_ACID",
                severity=Severity.BLOCK, scope=Scope.SAME_ROOM,
                hazard_summary="Lethal HCN gas",
                reaction_detail="Acid releases HCN.",
                mitigation="Separate rooms.", citation="EPA",
            ),
        ],
        pair_overrides=[
            PairOverride(
                id=1, cas_a="7697-37-2", cas_b="7647-01-0",
                severity=Severity.BLOCK, scope=Scope.SAME_SHELF,
                hazard_summary="Forms Aqua Regia",
                reaction_detail="Cl2 and NOCl gas release.",
                mitigation="Separate oxidizing acids.", citation="ACS",
            ),
            PairOverride(
                id=2, cas_a="7647-01-0", cas_b="7664-93-9",
                severity=Severity.ALLOW, scope=Scope.SAME_SHELF,
                hazard_summary="Sealed mineral acids allowed",
                reaction_detail="Routine lab practice.",
                mitigation="Sealed caps + spill tray.", citation="OSHA",
            ),
        ],
        rule_version="test-1.0",
    )


def test_canonical_pair_is_symmetric() -> None:
    assert canonical_pair("OXIDIZER", "FLAMMABLE") == canonical_pair("FLAMMABLE", "OXIDIZER")


def test_multi_group_chemical_triggers_both_hazards() -> None:
    engine = _make_engine()
    nitric = ChemicalProfile(
        id=1, cas_number="7697-37-2", name="Nitric Acid", formula="HNO3",
        phase=Phase.LIQUID, reactivity_groups=frozenset({"STRONG_ACID", "OXIDIZER"}),
        required_cabinets=frozenset({CabinetType.OXIDIZING_ACID}),
    )
    acetone = ChemicalProfile(
        id=2, cas_number="67-64-1", name="Acetone", formula="CH3COCH3",
        phase=Phase.LIQUID, reactivity_groups=frozenset({"FLAMMABLE"}),
        required_cabinets=frozenset({CabinetType.FLAMMABLE}),
    )
    naoh = ChemicalProfile(
        id=3, cas_number="1310-73-2", name="Sodium Hydroxide", formula="NaOH",
        phase=Phase.SOLID, reactivity_groups=frozenset({"STRONG_BASE"}),
        required_cabinets=frozenset({CabinetType.BASE}),
    )
    mixed_zone = ZoneSnapshot.from_chemicals(
        id=1, code="Z1", name="Mixed", building="B1", room="R1", cabinet="C1", shelf="S1",
        cabinet_type=CabinetType.OXIDIZING_ACID, capacity_items=5, current_items=2,
        chemicals=[acetone, naoh],
    )
    result = engine.evaluate_placement(nitric, mixed_zone)
    assert result.verdict == Verdict.BLOCK
    rule_ids = {f.rule_id for f in result.findings}
    assert "GR-001" in rule_ids
    assert "GR-002" in rule_ids


def test_cas_override_blocks_same_group_hazard() -> None:
    engine = _make_engine()
    nitric = ChemicalProfile(
        id=1, cas_number="7697-37-2", name="Nitric Acid", formula="HNO3",
        phase=Phase.LIQUID, reactivity_groups=frozenset({"STRONG_ACID", "OXIDIZER"}),
        required_cabinets=frozenset({CabinetType.OXIDIZING_ACID, CabinetType.ACID}),
    )
    hcl = ChemicalProfile(
        id=2, cas_number="7647-01-0", name="HCl", formula="HCl",
        phase=Phase.LIQUID, reactivity_groups=frozenset({"STRONG_ACID"}),
        required_cabinets=frozenset({CabinetType.ACID}),
    )
    zone = ZoneSnapshot.from_chemicals(
        id=1, code="ACID-1", name="Acid Shelf", building="B1", room="R1", cabinet="C1", shelf="S1",
        cabinet_type=CabinetType.ACID, capacity_items=5, current_items=1, chemicals=[hcl],
    )
    result = engine.evaluate_placement(nitric, zone)
    assert result.verdict == Verdict.BLOCK
    assert any(f.rule_kind == "CAS_OVERRIDE" and f.rule_id == "CO-001" for f in result.findings)


def test_cas_allow_override_exempts_group_caution() -> None:
    engine = _make_engine()
    h2so4 = ChemicalProfile(
        id=1, cas_number="7664-93-9", name="Sulfuric Acid", formula="H2SO4",
        phase=Phase.LIQUID, reactivity_groups=frozenset({"STRONG_ACID", "DEHYDRATING_AGENT"}),
        required_cabinets=frozenset({CabinetType.ACID}),
    )
    hcl = ChemicalProfile(
        id=2, cas_number="7647-01-0", name="HCl", formula="HCl",
        phase=Phase.LIQUID, reactivity_groups=frozenset({"STRONG_ACID", "AQUEOUS_SOLUTION"}),
        required_cabinets=frozenset({CabinetType.ACID}),
    )
    zone = ZoneSnapshot.from_chemicals(
        id=1, code="ACID-1", name="Acid Shelf", building="B1", room="R1", cabinet="C1", shelf="S1",
        cabinet_type=CabinetType.ACID, capacity_items=5, current_items=1, chemicals=[hcl],
    )
    result = engine.evaluate_placement(h2so4, zone)
    assert result.verdict == Verdict.ALLOW
    assert result.exemptions_applied


def test_fail_closed_unclassified_chemical() -> None:
    engine = _make_engine()
    mystery = ChemicalProfile(
        id=99, cas_number="123-45-6", name="Unreviewed Sample", formula="",
        phase=Phase.LIQUID, reactivity_groups=frozenset(),
    )
    empty = ZoneSnapshot.from_chemicals(
        id=1, code="GEN-1", name="Empty", building="B1", room="R1", cabinet="C1", shelf="S1",
        cabinet_type=CabinetType.GENERAL, capacity_items=5, current_items=0, chemicals=[],
    )
    result = engine.evaluate_placement(mystery, empty)
    assert result.verdict == Verdict.MANUAL_REVIEW
    assert result.findings[0].rule_kind == "FAIL_CLOSED"


def test_same_room_scope_and_zone_recommendation() -> None:
    engine = _make_engine()
    cyanide = ChemicalProfile(
        id=1, cas_number="143-33-9", name="Sodium Cyanide", formula="NaCN",
        phase=Phase.SOLID, reactivity_groups=frozenset({"CYANIDE"}),
        required_cabinets=frozenset({CabinetType.TOXIC}),
    )
    hcl = ChemicalProfile(
        id=2, cas_number="7647-01-0", name="HCl", formula="HCl",
        phase=Phase.LIQUID, reactivity_groups=frozenset({"STRONG_ACID"}),
        required_cabinets=frozenset({CabinetType.ACID}),
    )
    same_room = ZoneSnapshot.from_chemicals(
        id=1, code="TOX-R1", name="Toxic in R1", building="B1", room="R1", cabinet="C-TOX", shelf="S1",
        cabinet_type=CabinetType.TOXIC, capacity_items=4, current_items=0,
        chemicals=[], room_neighbor_chemicals=[hcl],
    )
    separate_room = ZoneSnapshot.from_chemicals(
        id=2, code="TOX-R2", name="Toxic in R2", building="B1", room="R2", cabinet="C-TOX2", shelf="S1",
        cabinet_type=CabinetType.TOXIC, capacity_items=4, current_items=0,
        chemicals=[], room_neighbor_chemicals=[],
    )
    assert engine.evaluate_placement(cyanide, same_room).verdict == Verdict.BLOCK
    assert [r.zone_code for r in engine.recommend_zones(cyanide, [same_room, separate_room])] == ["TOX-R2"]
