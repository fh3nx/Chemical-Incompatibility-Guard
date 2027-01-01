"""CAS Registry Number format and Mod-10 check-digit validator.

Every real chemical assigned by the Chemical Abstracts Service has a unique
identifier shaped like:

    [2 to 7 digits] - [2 digits] - [1 check digit]

Check-digit algorithm (weighted Mod-10 sum):
    1. Remove hyphens and split off the last digit (the check digit).
    2. Walk the remaining digits from RIGHT to LEFT, multiplying by weights
       1, 2, 3, 4, ...
    3. Sum those products and take remainder mod 10.
    4. That remainder MUST equal the check digit.

Example — Sulfuric Acid (7664-93-9):
    digits before check digit: 7, 6, 6, 4, 9, 3
    weighted sum from right:   3*1 + 9*2 + 4*3 + 6*4 + 6*5 + 7*6 = 129
    129 mod 10 = 9  (matches check digit 9)

Validating this check digit catches typos immediately before data enters
the safety database.
"""

from __future__ import annotations

import re

_CAS_PATTERN = re.compile(r"^([1-9][0-9]{1,6})-([0-9]{2})-([0-9])$")


class CasValidationError(ValueError):
    """Raised when a CAS Registry Number fails format or check-digit checks."""


def normalize_cas(raw: str) -> str:
    """Strip surrounding whitespace from a raw CAS string."""
    return raw.strip()


def validate_cas(raw: str) -> str:
    """Validate format and Mod-10 check digit; return normalized CAS string.

    Raises CasValidationError with a clear message if invalid.
    """
    cas = normalize_cas(raw)
    match = _CAS_PATTERN.match(cas)
    if not match:
        raise CasValidationError(
            f"Invalid CAS format '{cas}'. Expected NNNNNNN-NN-N (2-7 digits, 2 digits, 1 check digit)."
        )

    part_a, part_b, check_str = match.groups()
    body = part_a + part_b
    expected = int(check_str)

    # Walk digits right-to-left with increasing weights 1, 2, 3, ...
    weighted_sum = sum(
        int(digit) * weight for weight, digit in enumerate(reversed(body), start=1)
    )
    computed = weighted_sum % 10

    if computed != expected:
        raise CasValidationError(
            f"Invalid CAS check digit for '{cas}': expected {computed}, got {expected}."
        )

    return cas


def is_valid_cas(raw: str) -> bool:
    """Return True if `raw` is a syntactically valid CAS number with matching check digit."""
    try:
        validate_cas(raw)
        return True
    except CasValidationError:
        return False
