"""Database engine and session management.

SQLite is used for the prototype. Only SQLAlchemy ORM constructs are used, so
switching DATABASE_URL to PostgreSQL later requires no model changes.
"""
from collections.abc import Iterator
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import get_settings


class Base(DeclarativeBase):
    """Declarative base for all ORM models."""


def _make_engine(url: str) -> Engine:
    is_sqlite = url.startswith("sqlite")
    if is_sqlite and ":memory:" not in url:
        # Make sure the folder holding the .db file exists.
        db_file = Path(url.replace("sqlite:///", "", 1))
        db_file.parent.mkdir(parents=True, exist_ok=True)

    busy_ms = get_settings().sqlite_busy_timeout_ms
    # `timeout` is sqlite3's own busy wait (seconds); several camera threads and the API write concurrently.
    connect_args = {"check_same_thread": False, "timeout": busy_ms / 1000.0} if is_sqlite else {}
    engine = create_engine(url, connect_args=connect_args, future=True, pool_pre_ping=True)

    if is_sqlite:
        @event.listens_for(engine, "connect")
        def _sqlite_pragmas(dbapi_conn, _record):  # pragma: no cover - trivial
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")   # enforce relationships
            cur.execute("PRAGMA journal_mode=WAL")  # allow reads during writes
            cur.execute(f"PRAGMA busy_timeout={int(busy_ms)}")   # wait for a lock instead of failing at once
            cur.execute("PRAGMA synchronous=NORMAL")  # safe with WAL: a crash can lose the last commits, never corrupt the file
            cur.close()

    return engine


engine = _make_engine(get_settings().sqlalchemy_url)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    """FastAPI dependency yielding a session that is always closed."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def database_health(bind: Engine | None = None) -> dict:
    """Round-trip latency of a trivial query; used by the readiness check."""
    import time
    from sqlalchemy import text
    start = time.perf_counter()
    try:
        with (bind or engine).connect() as conn:
            conn.execute(text("SELECT 1"))
        return {"ok": True, "latency_ms": round((time.perf_counter() - start) * 1000, 2), "error": None}
    except Exception as exc:
        return {"ok": False, "latency_ms": None, "error": type(exc).__name__}


def checkpoint_wal(bind: Engine | None = None) -> bool:
    """Fold the write-ahead log into the main file (called on clean shutdown). False when it could not be done."""
    from sqlalchemy import text
    target = bind or engine
    if target.dialect.name != "sqlite":
        return True
    try:
        with target.connect() as conn:
            conn.execute(text("PRAGMA wal_checkpoint(TRUNCATE)"))
        return True
    except Exception:
        return False


def init_db(bind: Engine | None = None) -> None:
    """Create all tables if they do not exist (idempotent)."""
    import app.models  # noqa: F401  (registers all models)

    target = bind or engine
    Base.metadata.create_all(bind=target)
    add_missing_columns(target)
    relax_not_null(target, [("analyses", "video_id"), ("zones", "video_id"), ("lines", "video_id")])
    from app.core.crypto import encrypt_legacy_credentials   # Milestone 12: camera credentials written as plaintext by M10
    encrypt_legacy_credentials(target)


def add_missing_columns(bind: Engine) -> list[str]:
    """Additive-only schema sync for existing databases.

    `create_all` never alters an existing table, so a database created by an older
    milestone would lack newer columns. This adds any missing column that the
    models declare with a server default (so old rows stay valid). It never drops,
    renames or retypes anything; a real migration tool (Alembic) is still the
    right answer once changes get more complex. Returns the added "table.column"s.
    """
    from sqlalchemy import inspect, text

    added: list[str] = []
    inspector = inspect(bind)
    with bind.begin() as conn:
        for table in Base.metadata.sorted_tables:
            if not inspector.has_table(table.name):
                continue
            existing = {c["name"] for c in inspector.get_columns(table.name)}
            for column in table.columns:
                if column.name in existing:
                    continue
                if column.server_default is None and not column.nullable:
                    continue  # cannot be added safely; leave it to a real migration
                ddl = column.type.compile(dialect=bind.dialect)
                default = f" DEFAULT {column.server_default.arg.text}" if column.server_default is not None else ""
                conn.execute(text(f'ALTER TABLE "{table.name}" ADD COLUMN "{column.name}" {ddl}{default}'))
                added.append(f"{table.name}.{column.name}")
    return added


def relax_not_null(bind: Engine, columns: list[tuple[str, str]]) -> list[str]:
    """Make columns nullable in an existing SQLite database (Milestone 10: a live session or a camera zone has no video).

    SQLite cannot drop NOT NULL in place, so the table is rebuilt with the model's definition and its rows are copied,
    using the documented procedure (create new, copy, drop old, rename, recreate indexes) with foreign keys off.
    Only runs for a column that is still NOT NULL while the model says nullable; new databases never need it.
    Returns the "table.column"s that were relaxed."""
    from sqlalchemy import inspect, text

    if bind.dialect.name != "sqlite":
        return []
    inspector = inspect(bind)
    todo: dict[str, list[str]] = {}
    for table, column in columns:
        if not inspector.has_table(table):
            continue
        info = {c["name"]: c for c in inspector.get_columns(table)}
        if column in info and not info[column]["nullable"] and Base.metadata.tables[table].c[column].nullable:
            todo.setdefault(table, []).append(column)
    relaxed: list[str] = []
    for table_name, cols in todo.items():
        model = Base.metadata.tables[table_name]
        old_cols = [c["name"] for c in inspector.get_columns(table_name)]
        shared = [c.name for c in model.columns if c.name in old_cols]
        tmp_name = f"{table_name}__m10new"
        with bind.connect() as conn:
            conn.exec_driver_sql("PRAGMA foreign_keys=OFF")
            try:
                conn.exec_driver_sql(f'DROP TABLE IF EXISTS "{tmp_name}"')
                tmp = model.to_metadata(Base.metadata, name=tmp_name)   # same columns, FKs and constraints
                tmp.indexes.clear()                                       # indexes are recreated after the rename
                tmp.create(conn)
                col_sql = ", ".join(f'"{c}"' for c in shared)
                conn.execute(text(f'INSERT INTO "{tmp_name}" ({col_sql}) SELECT {col_sql} FROM "{table_name}"'))
                conn.exec_driver_sql(f'DROP TABLE "{table_name}"')
                conn.exec_driver_sql(f'ALTER TABLE "{tmp_name}" RENAME TO "{table_name}"')
                for index in model.indexes:
                    index.create(conn, checkfirst=True)
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                Base.metadata.remove(Base.metadata.tables[tmp_name])
                conn.exec_driver_sql("PRAGMA foreign_keys=ON")
        relaxed.extend(f"{table_name}.{c}" for c in cols)
    return relaxed
