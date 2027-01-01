"""Chemical catalog endpoints: search, inspect, register, and CAS check-digit test."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from chem_guard.api.deps import get_db
from chem_guard.api.schemas import (
    CasValidateResponse,
    ChemicalCreateRequest,
    ChemicalOut,
)
from chem_guard.db.models import Chemical, ChemicalAlias, ReactivityGroup
from chem_guard.domain.cas import CasValidationError, validate_cas
from chem_guard.domain.types import CabinetType, Phase

router = APIRouter(prefix="/chemicals", tags=["chemicals"])


def serialize_chemical(chem: Chemical) -> ChemicalOut:
    return ChemicalOut(
        id=chem.id,
        cas_number=chem.cas_number,
        name=chem.name,
        formula=chem.formula,
        phase=Phase(chem.phase),
        reactivity_groups=sorted(g.code for g in chem.reactivity_groups),
        required_cabinets=[CabinetType(c) for c in chem.required_cabinets],
        ghs_codes=chem.ghs_codes,
        aliases=sorted(a.alias for a in chem.aliases),
        notes=chem.notes,
        is_verified=chem.is_verified,
    )


@router.get("/validate-cas/{cas_number}", response_model=CasValidateResponse)
def validate_cas_endpoint(cas_number: str) -> CasValidateResponse:
    """Validate CAS Registry Number format and weighted Mod-10 check digit."""
    try:
        normalized = validate_cas(cas_number)
    except CasValidationError as exc:
        return CasValidateResponse(
            cas_input=cas_number,
            valid=False,
            error=str(exc),
            explanation="Check digit mismatch or invalid format; rejected before DB lookup.",
        )

    digits = normalized.replace("-", "")[:-1]
    terms = [f"{d}*{w}" for w, d in enumerate(reversed(digits), start=1)]
    total = sum(int(d) * w for w, d in enumerate(reversed(digits), start=1))
    return CasValidateResponse(
        cas_input=cas_number,
        valid=True,
        normalized_cas=normalized,
        explanation=f"({' + '.join(terms)}) = {total}; {total} mod 10 = {total % 10} (matches check digit).",
    )


@router.get("", response_model=list[ChemicalOut])
def list_chemicals(
    q: str | None = Query(None, description="Filter by name, formula, CAS, or alias"),
    session: Session = Depends(get_db),
) -> list[ChemicalOut]:
    chems = session.execute(select(Chemical).order_by(Chemical.name)).scalars().all()
    if q:
        needle = q.strip().lower()
        filtered = []
        for c in chems:
            haystack = " ".join(
                [c.name.lower(), c.cas_number.lower(), c.formula.lower(), *(a.alias_normalized for a in c.aliases)]
            )
            if needle in haystack:
                filtered.append(c)
        chems = filtered
    return [serialize_chemical(c) for c in chems]


@router.post("", response_model=ChemicalOut, status_code=status.HTTP_201_CREATED)
def register_chemical(
    payload: ChemicalCreateRequest,
    session: Session = Depends(get_db),
) -> ChemicalOut:
    """Register a new chemical after validating its CAS check digit."""
    try:
        cas = validate_cas(payload.cas_number)
    except CasValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    existing = session.execute(
        select(Chemical).where(Chemical.cas_number == cas)
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=409,
            detail=f"Chemical with CAS {cas} already exists ({existing.name}).",
        )

    groups: list[ReactivityGroup] = []
    if payload.reactivity_groups:
        requested = sorted({g.strip().upper() for g in payload.reactivity_groups})
        found = session.execute(
            select(ReactivityGroup).where(ReactivityGroup.code.in_(requested))
        ).scalars().all()
        found_codes = {g.code for g in found}
        missing = [code for code in requested if code not in found_codes]
        if missing:
            raise HTTPException(
                status_code=422,
                detail=f"Unknown reactivity group code(s): {', '.join(missing)}",
            )
        groups = list(found)

    chem = Chemical(
        cas_number=cas,
        name=payload.name.strip(),
        formula=payload.formula.strip(),
        phase=payload.phase.value,
        required_cabinets=[c.value for c in payload.required_cabinets],
        ghs_codes=[g.strip().upper() for g in payload.ghs_codes if g.strip()],
        notes=payload.notes.strip(),
        is_verified=bool(groups),
        reactivity_groups=groups,
    )
    session.add(chem)
    session.flush()

    seen: set[str] = set()
    for raw_alias in [chem.name, chem.formula, *payload.aliases]:
        cleaned = raw_alias.strip()
        norm = " ".join(cleaned.lower().split())
        if not cleaned or norm in seen:
            continue
        seen.add(norm)
        alias_taken = session.execute(
            select(ChemicalAlias).where(ChemicalAlias.alias_normalized == norm)
        ).scalar_one_or_none()
        if alias_taken is None:
            session.add(
                ChemicalAlias(
                    chemical_id=chem.id,
                    alias=cleaned,
                    alias_normalized=norm,
                )
            )

    session.commit()
    session.refresh(chem)
    return serialize_chemical(chem)
