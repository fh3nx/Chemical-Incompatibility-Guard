"""Shared domain enums and ordering rules.

Using StrEnum makes every value readable in logs, JSON payloads, and SQL rows
while keeping strict type safety inside Python.
"""

from __future__ import annotations

from enum import StrEnum


class Verdict(StrEnum):
    """Final safety decision returned for a placement check."""

    ALLOW = "ALLOW"
    CAUTION = "CAUTION"
    BLOCK = "BLOCK"
    MANUAL_REVIEW = "MANUAL_REVIEW"


class Severity(StrEnum):
    """Severity of an individual compatibility rule or override."""

    ALLOW = "ALLOW"          # Used in CAS overrides to exempt a broad group rule
    CAUTION = "CAUTION"      # Allowed only with controls (e.g. secondary tray)
    BLOCK = "BLOCK"          # Hard stop — incompatible or unsafe cabinet
    MANUAL_REVIEW = "MANUAL_REVIEW"  # Fail-closed stop — insufficient hazard data


class Scope(StrEnum):
    """Physical distance level at which a rule must be enforced.

    Ordered from tightest (SAME_BIN) to widest (SAME_ROOM).
    If a rule forbids two chemicals in the SAME_CABINET, it automatically
    forbids them on the SAME_SHELF and in the SAME_BIN as well.
    """

    SAME_BIN = "SAME_BIN"
    SAME_SHELF = "SAME_SHELF"
    SAME_CABINET = "SAME_CABINET"
    SAME_ROOM = "SAME_ROOM"


_SCOPE_RANK: dict[Scope, int] = {
    Scope.SAME_BIN: 0,
    Scope.SAME_SHELF: 1,
    Scope.SAME_CABINET: 2,
    Scope.SAME_ROOM: 3,
}


def scope_applies(rule_scope: Scope, check_level: Scope) -> bool:
    """Return True if a rule defined at `rule_scope` applies at `check_level`.

    Example:
        - A SAME_CABINET rule applies when checking SAME_SHELF (rank 1 <= 2).
        - A SAME_SHELF rule does NOT apply when comparing different shelves in
          the SAME_CABINET (rank 2 <= 1 is False).
    """
    return _SCOPE_RANK[check_level] <= _SCOPE_RANK[rule_scope]


class Phase(StrEnum):
    """Physical state of a stored chemical under ambient conditions."""

    SOLID = "solid"
    LIQUID = "liquid"
    GAS = "gas"


class CabinetType(StrEnum):
    """Dedicated physical cabinet/zone classification."""

    GENERAL = "GENERAL"
    FLAMMABLE = "FLAMMABLE"
    ACID = "ACID"
    OXIDIZING_ACID = "OXIDIZING_ACID"
    BASE = "BASE"
    OXIDIZER = "OXIDIZER"
    WATER_REACTIVE = "WATER_REACTIVE"
    TOXIC = "TOXIC"
