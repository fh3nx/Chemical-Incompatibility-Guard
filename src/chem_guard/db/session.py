"""SQLAlchemy session management and concurrency-safe zone locking.

Why `acquire_zone_write_lock` matters (TOCTOU prevention):
    If two lab staff simultaneously check Shelf A1 for incompatible chemicals,
    both dry-runs can return ALLOW. Without a write lock inside the placement
    transaction, both commits succeed and create a dangerous mixture.
    - On PostgreSQL, we lock the target StorageZone row with SELECT ... FOR UPDATE.
    - On SQLite, we escalate to BEGIN IMMEDIATE (or savepoint-safe write lock)
      so concurrent writers serialize safely before reading the shelf contents.
"""

from __future__ import annotations

from collections.abc import Generator

from sqlalchemy import create_engine, event, select, update
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Base(DeclarativeBase):
    """Shared declarative base for all ORM models."""


def _configure_sqlite_pragmas(dbapi_connection, _connection_record) -> None:
    """Enable foreign keys, WAL mode, and busy timeout for SQLite."""
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON;")
    cursor.execute("PRAGMA journal_mode=WAL;")
    cursor.execute("PRAGMA busy_timeout=5000;")
    cursor.close()


class DatabaseManager:
    """Holds engine + session factory cleanly (easy to override in tests)."""

    def __init__(self, database_url: str) -> None:
        self.database_url = database_url
        connect_args: dict[str, object] = {}
        if database_url.startswith("sqlite"):
            connect_args["check_same_thread"] = False

        self.engine: Engine = create_engine(
            database_url,
            connect_args=connect_args,
            future=True,
            pool_pre_ping=True,
        )
        if database_url.startswith("sqlite"):
            event.listen(self.engine, "connect", _configure_sqlite_pragmas)

        self.session_factory = sessionmaker(
            bind=self.engine,
            autoflush=False,
            expire_on_commit=False,
            class_=Session,
        )

    def create_schema(self) -> None:
        Base.metadata.create_all(bind=self.engine)

    def drop_schema(self) -> None:
        Base.metadata.drop_all(bind=self.engine)

    def get_session(self) -> Generator[Session, None, None]:
        session = self.session_factory()
        try:
            yield session
        finally:
            session.close()


def acquire_zone_write_lock(session: Session, zone_model: type[Base], zone_id: int) -> None:
    """Acquire an exclusive lock on the target zone inside the active transaction."""
    dialect = session.bind.dialect.name if session.bind is not None else ""
    table = zone_model.__table__
    id_col = table.c["id"]
    if dialect == "postgresql":
        session.execute(
            select(id_col).where(id_col == zone_id).with_for_update()
        ).scalar_one_or_none()
    elif dialect == "sqlite":
        # Acquire SQLite's RESERVED write lock up front by performing a no-op
        # UPDATE on the target zone row inside the current transaction.
        # This avoids manual BEGIN statements colliding with SQLAlchemy autobegin.
        session.execute(
            update(zone_model).where(id_col == zone_id).values(id=id_col)
        )
