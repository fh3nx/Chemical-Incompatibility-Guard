"""Service layer bridging FastAPI routes, SQLAlchemy DB, and pure domain engine."""

from chem_guard.services.audit import record_audit_event, scan_facility_conflicts
from chem_guard.services.placement import (
    PlacementConflictError,
    PlacementOutcome,
    ZoneNotFoundError,
    build_engine,
    build_zone_snapshots,
    check_placement,
    move_inventory_item,
    remove_inventory_item,
    store_chemical_atomically,
)
from chem_guard.services.resolver import (
    ResolutionResult,
    resolve_chemical_query,
    to_chemical_profile,
)

__all__ = [
    "PlacementConflictError",
    "PlacementOutcome",
    "ResolutionResult",
    "ZoneNotFoundError",
    "build_engine",
    "build_zone_snapshots",
    "check_placement",
    "move_inventory_item",
    "record_audit_event",
    "remove_inventory_item",
    "resolve_chemical_query",
    "scan_facility_conflicts",
    "store_chemical_atomically",
    "to_chemical_profile",
]
