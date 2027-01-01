"""Pure deterministic domain layer (zero database or HTTP dependencies)."""

from chem_guard.domain.cas import (
    CasValidationError,
    is_valid_cas,
    normalize_cas,
    validate_cas,
)
from chem_guard.domain.engine import (
    ChemicalProfile,
    CompatibilityEngine,
    ConflictFinding,
    EvaluationResult,
    GroupRule,
    PairOverride,
    ZoneRecommendation,
    ZoneSnapshot,
    canonical_pair,
)
from chem_guard.domain.types import (
    CabinetType,
    Phase,
    Scope,
    Severity,
    Verdict,
    scope_applies,
)

__all__ = [
    "CabinetType",
    "CasValidationError",
    "ChemicalProfile",
    "CompatibilityEngine",
    "ConflictFinding",
    "EvaluationResult",
    "GroupRule",
    "PairOverride",
    "Phase",
    "Scope",
    "Severity",
    "Verdict",
    "ZoneRecommendation",
    "ZoneSnapshot",
    "canonical_pair",
    "is_valid_cas",
    "normalize_cas",
    "scope_applies",
    "validate_cas",
]
