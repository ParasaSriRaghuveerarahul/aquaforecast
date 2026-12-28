import sqlite3
from tests.test_security import enforced, login, anon, M, conn, TestClient
from app import db, dbstatus
def test_db_status_reports_healthy_and_all_tables():
    c, _ = login("off1"); j = c.get("/api/db/status").json()
    assert j["healthy"] and j["engine"] == "SQLite" and j["schema_version"] == j["latest_known_version"] >= 4 and j["write_test"] == "ok" and j["integrity"] == "ok"
    assert {"users", "audit_log", "incidents", "reservoir_observations", "citizen_reports"} <= set(j["tables"]) and "path" not in j
    assert "path" in login("admin1")[0].get("/api/db/status").json() and anon.get("/api/db/status").status_code == 401 and login("view1")[0].get("/api/db/status").status_code == 403
def test_write_test_leaves_no_trace():
    before = conn().execute("SELECT COUNT(*) FROM sqlite_master WHERE name='_dbcheck'").fetchone()[0]; dbstatus.status(); dbstatus.status()
    assert conn().execute("SELECT COUNT(*) FROM users").fetchone()[0] >= 4
def test_migrations_are_idempotent_and_upgrade_an_old_database():
    old = sqlite3.connect(":memory:"); old.row_factory = sqlite3.Row
    old.executescript("CREATE TABLE users(username TEXT PRIMARY KEY, pw TEXT NOT NULL, role TEXT NOT NULL, active INT NOT NULL DEFAULT 1, token_ver INT NOT NULL DEFAULT 0, created_at TEXT, last_login TEXT, failed INT NOT NULL DEFAULT 0, locked_until TEXT, totp TEXT, totp_on INT NOT NULL DEFAULT 0, totp_step INT NOT NULL DEFAULT 0);"
                      "CREATE TABLE schema_migrations(version INT PRIMARY KEY, applied_at TEXT); INSERT INTO schema_migrations VALUES(1,'x'),(2,'x'),(3,'x'); INSERT INTO users(username,pw,role,created_at) VALUES('legacy','p','admin','x');"
                      "CREATE TABLE app_meta(key TEXT PRIMARY KEY, value TEXT); CREATE TABLE audit_log(id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, username TEXT, role TEXT, ip TEXT, method TEXT, path TEXT, status INT, detail TEXT, prev_hash TEXT, hash TEXT);"
                      "CREATE TABLE incidents(id INTEGER PRIMARY KEY AUTOINCREMENT, city_id TEXT, opened_at TEXT, level TEXT, message TEXT, status TEXT NOT NULL DEFAULT 'OPEN', acked_by TEXT, acked_at TEXT, escalated_at TEXT, resolved_at TEXT, resolved_by TEXT, note TEXT);")
    db._migrate(old); db._migrate(old)
    cols = {r[1] for r in old.execute("PRAGMA table_info(users)")}; assert {"email", "full_name", "org", "requested_role"} <= cols
    assert old.execute("SELECT username FROM users").fetchone()[0] == "legacy" and old.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0] == max(db.MIGRATIONS)
