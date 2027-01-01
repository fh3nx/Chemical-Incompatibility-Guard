"""Unit tests for CAS Registry Number format and Mod-10 check-digit validation."""

import pytest

from chem_guard.domain.cas import CasValidationError, is_valid_cas, validate_cas


@pytest.mark.parametrize(
    "cas",
    [
        "67-64-1",     # Acetone
        "64-17-5",     # Ethanol
        "7647-01-0",   # Hydrochloric Acid
        "7664-93-9",   # Sulfuric Acid
        "7697-37-2",   # Nitric Acid
        "1310-73-2",   # Sodium Hydroxide
        "1336-21-6",   # Ammonia Solution
        "7681-52-9",   # Sodium Hypochlorite (Bleach)
        "7440-23-5",   # Sodium Metal
        "143-33-9",    # Sodium Cyanide
        "7647-14-5",   # Sodium Chloride
        "7732-18-5",   # Distilled Water
        " 7664-93-9 ", # Trims whitespace
    ],
)
def test_valid_cas_numbers(cas: str) -> None:
    assert is_valid_cas(cas)
    assert validate_cas(cas) == cas.strip()


@pytest.mark.parametrize(
    "bad_cas",
    [
        "7664-93-8",
        "7697-37-0",
        "07-64-1",
        "12345678-90-1",
        "7664939",
        "7664-9-9",
        "not-a-cas",
        "",
    ],
)
def test_invalid_cas_numbers(bad_cas: str) -> None:
    assert not is_valid_cas(bad_cas)
    with pytest.raises(CasValidationError):
        validate_cas(bad_cas)
