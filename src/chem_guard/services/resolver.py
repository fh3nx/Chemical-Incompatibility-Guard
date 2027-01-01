"""Fail-closed chemical resolver.

Accepted inputs:
    1. Valid CAS Registry Number (e.g., "7697-37-2")
    2. Exact canonical name, formula, or registered alias (case-insensitive)

Crucial safety rule:
    If the input does NOT match a verified chemical deterministically, this
    resolver returns `matched=False` instead of guessing with fuzzy matching.
    Callers MUST fail closed (MANUAL_REVIEW) and can show close suggestions
    for the human operator to confirm explicitly.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from chem_guard.db.models import Chemical, ChemicalAlias
from chem_guard.domain.cas import CasValidationError, is_valid_cas, validate_cas
from chem_guard.domain.engine import ChemicalProfile
from chem_guard.domain.types import CabinetType, Phase


def _normalize_text(raw: str) -> str:
    return " ".join(raw.strip().lower().split())


@dataclass(frozen=True)
class ResolutionResult:
    query: str
    chemical: Chemical | None
    matched_by: str | None          # "cas" | "name" | "alias" | None
    cas_error: str | None
    suggestions: tuple[str, ...]    # Human-confirmation hints only (never auto-selected)


def to_chemical_profile(chem: Chemical) -> ChemicalProfile:
    """Convert an ORM Chemical row into the pure immutable engine profile."""
    return ChemicalProfile(
        id=chem.id,
        cas_number=chem.cas_number,
        name=chem.name,
        formula=chem.formula,
        phase=Phase(chem.phase),
        reactivity_groups=frozenset(g.code for g in chem.reactivity_groups),
        required_cabinets=frozenset(CabinetType(c) for c in chem.required_cabinets),
    )


def resolve_chemical_query(session: Session, raw_query: str) -> ResolutionResult:
    """Resolve user input (CAS, name, formula, alias) strictly and deterministically."""
    cleaned = raw_query.strip()
    if not cleaned:
        return ResolutionResult(
            query=raw_query,
            chemical=None,
            matched_by=None,
            cas_error="Chemical query cannot be empty.",
            suggestions=(),
        )

    # 1. Check if input looks like a CAS number (digits + hyphens only)
    looks_like_cas = all(ch.isdigit() or ch == "-" for ch in cleaned) and "-" in cleaned
    cas_error: str | None = None
    if looks_like_cas:
        try:
            cas = validate_cas(cleaned)
        except CasValidationError as exc:
            cas_error = str(exc)
            return ResolutionResult(
                query=cleaned,
                chemical=None,
                matched_by=None,
                cas_error=cas_error,
                suggestions=(),
            )

        chem = session.execute(
            select(Chemical).where(Chemical.cas_number == cas)
        ).scalar_one_or_none()
        if chem is not None:
            return ResolutionResult(
                query=cleaned,
                chemical=chem,
                matched_by="cas",
                cas_error=None,
                suggestions=(),
            )

    # 2. Exact case-insensitive match on canonical name
    norm = _normalize_text(cleaned)
    all_chemicals = session.execute(select(Chemical)).scalars().all()
    for chem in all_chemicals:
        if _normalize_text(chem.name) == norm:
            return ResolutionResult(
                query=cleaned,
                chemical=chem,
                matched_by="name",
                cas_error=None,
                suggestions=(),
            )

    # 3. Exact normalized alias / formula match
    alias_row = session.execute(
        select(ChemicalAlias).where(ChemicalAlias.alias_normalized == norm)
    ).scalar_one_or_none()
    if alias_row is not None:
        return ResolutionResult(
            query=cleaned,
            chemical=alias_row.chemical,
            matched_by="alias",
            cas_error=None,
            suggestions=(),
        )

    # 4. Fail closed — provide substring suggestions for human confirmation only
    suggestions: list[str] = []
    if len(norm) >= 2 and not is_valid_cas(cleaned):
        for chem in all_chemicals:
            haystack = " ".join(
                [chem.name.lower(), chem.formula.lower(), *(a.alias_normalized for a in chem.aliases)]
            )
            if norm in haystack:
                suggestions.append(f"{chem.name} ({chem.cas_number})")

    return ResolutionResult(
        query=cleaned,
        chemical=None,
        matched_by=None,
        cas_error=cas_error,
        suggestions=tuple(sorted(set(suggestions))[:5]),
    )
