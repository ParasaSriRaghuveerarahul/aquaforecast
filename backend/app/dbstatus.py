"""Database self-check: engine, schema version, every table with its row count, integrity, and a real write test that is rolled back.
The app uses SQLite (one file, WAL mode, versioned migrations applied automatically at start). PostgreSQL is prepared in database/schema.sql but is NOT wired in."""
import os, pathlib, sqlite3
from fastapi import APIRouter, Depends
from . import auth, db
from .db import conn, LOCK
router = APIRouter()
def status(show_path=False):
    with LOCK:
        c = conn(); out = dict(engine="SQLite", journal_mode=c.execute("PRAGMA journal_mode").fetchone()[0])
        out["schema_version"] = c.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0]; out["latest_known_version"] = max(db.MIGRATIONS)
        out["migrations_applied"] = [dict(version=r[0], applied_at=r[1]) for r in c.execute("SELECT version,applied_at FROM schema_migrations ORDER BY version")]
        out["tables"] = {r[0]: c.execute(f'SELECT COUNT(*) FROM "{r[0]}"').fetchone()[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")}
        out["integrity"] = c.execute("PRAGMA integrity_check").fetchone()[0]
        try:
            c.execute("SAVEPOINT dbcheck"); c.execute("CREATE TEMP TABLE IF NOT EXISTS _dbcheck(x INT)"); c.execute("INSERT INTO _dbcheck VALUES(1)"); ok = c.execute("SELECT COUNT(*) FROM _dbcheck").fetchone()[0] == 1
            c.execute("ROLLBACK TO dbcheck"); c.execute("RELEASE dbcheck"); out["write_test"] = "ok" if ok else "failed"
        except sqlite3.DatabaseError as e: out["write_test"] = f"failed: {e}"
    p = pathlib.Path(db.PATH); out["size_bytes"] = p.stat().st_size if db.PATH != ":memory:" and p.exists() else None; out["in_memory"] = db.PATH == ":memory:"
    out["healthy"] = out["integrity"] == "ok" and out["write_test"] == "ok" and out["schema_version"] == out["latest_known_version"]
    if show_path: out["path"] = str(p.resolve()) if db.PATH != ":memory:" else ":memory:"
    out["note"] = "SQLite is used for this prototype. For many users or high availability, move to PostgreSQL (not yet wired in)."
    return out
@router.get("/api/db/status")
def db_status(who=Depends(auth.require("officer"))): return status(show_path=who["role"] == "admin")
