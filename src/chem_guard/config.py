"""Application configuration loaded from environment variables.

Keeping settings centralized lets the same codebase run with zero-setup
SQLite in class/dev and switch to PostgreSQL in production by setting
CHEM_GUARD_DATABASE_URL.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DB_PATH = PROJECT_ROOT / "chem_guard.db"


@dataclass(frozen=True)
class Settings:
    app_name: str = "Chemical Store Incompatibility Guard"
    api_prefix: str = "/api/v1"
    database_url: str = os.getenv(
        "CHEM_GUARD_DATABASE_URL",
        f"sqlite:///{DEFAULT_DB_PATH}",
    )
    auto_seed: bool = os.getenv("CHEM_GUARD_AUTO_SEED", "true").lower() in {
        "1",
        "true",
        "yes",
    }
    allow_demo_reset: bool = os.getenv(
        "CHEM_GUARD_ALLOW_DEMO_RESET", "true"
    ).lower() in {"1", "true", "yes"}
    fail_closed_unknown: bool = True
    frontend_dir: Path = PROJECT_ROOT / "frontend"


def get_settings() -> Settings:
    return Settings()
