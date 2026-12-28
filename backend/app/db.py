import sqlite3, os, threading, datetime as dt
PATH = os.environ.get("AQUA_DB", "aqua.db")
LOCK = threading.RLock()
_c = None
def conn():
    global _c
    if _c is None:
        _c = sqlite3.connect(PATH, check_same_thread=False, timeout=10); _c.row_factory = sqlite3.Row
        _c.execute("PRAGMA busy_timeout=5000")
        if PATH != ":memory:":
            try: _c.execute("PRAGMA journal_mode=WAL"); _c.execute("PRAGMA synchronous=NORMAL")      # crash-safe, concurrent readers
            except sqlite3.DatabaseError: pass
        _c.executescript("""CREATE TABLE IF NOT EXISTS rainfall_forecasts(city_id TEXT,date TEXT,precip_mm REAL,fetched_at TEXT,source TEXT,PRIMARY KEY(city_id,date));
        CREATE TABLE IF NOT EXISTS rainfall_observations(city_id TEXT,date TEXT,precip_mm REAL,fetched_at TEXT,source TEXT,PRIMARY KEY(city_id,date));
        CREATE TABLE IF NOT EXISTS data_ingestion_logs(id INTEGER PRIMARY KEY,source TEXT,dataset TEXT,city_id TEXT,ts TEXT,records_received INT,records_valid INT,records_rejected INT,ok INT,error TEXT);
        CREATE TABLE IF NOT EXISTS simulation_runs(id INTEGER PRIMARY KEY,ts TEXT,city_id TEXT,request TEXT,result TEXT);
        CREATE TABLE IF NOT EXISTS reservoir_observations(city_id TEXT,reservoir TEXT,date TEXT,storage_pct REAL,uploaded_at TEXT,PRIMARY KEY(city_id,reservoir,date));
        CREATE TABLE IF NOT EXISTS weather_daily(city_id TEXT,date TEXT,kind TEXT,tmax REAL,tmin REAL,et0 REAL,fetched_at TEXT,PRIMARY KEY(city_id,date,kind));
        CREATE TABLE IF NOT EXISTS river_discharge(city_id TEXT,date TEXT,m3s REAL,fetched_at TEXT,PRIMARY KEY(city_id,date));
        CREATE TABLE IF NOT EXISTS nasa_rain(city_id TEXT,date TEXT,precip_mm REAL,fetched_at TEXT,PRIMARY KEY(city_id,date));
        CREATE INDEX IF NOT EXISTS i_obs ON rainfall_observations(city_id,date); CREATE INDEX IF NOT EXISTS i_log ON data_ingestion_logs(dataset,city_id,ts);""")
        _migrate(_c)
    return _c

# Versioned schema changes: each is applied once and recorded in schema_migrations (never edited after release; add a new number instead).
MIGRATIONS = {
    2: """CREATE TABLE IF NOT EXISTS app_meta(key TEXT PRIMARY KEY, value TEXT);
    CREATE TABLE IF NOT EXISTS users(username TEXT PRIMARY KEY, pw TEXT NOT NULL, role TEXT NOT NULL, active INT NOT NULL DEFAULT 1, token_ver INT NOT NULL DEFAULT 0,
        created_at TEXT, last_login TEXT, failed INT NOT NULL DEFAULT 0, locked_until TEXT);
    CREATE TABLE IF NOT EXISTS audit_log(id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, username TEXT, role TEXT, ip TEXT, method TEXT, path TEXT, status INT, detail TEXT, prev_hash TEXT, hash TEXT);
    CREATE TABLE IF NOT EXISTS incidents(id INTEGER PRIMARY KEY AUTOINCREMENT, city_id TEXT, opened_at TEXT, level TEXT, message TEXT, status TEXT NOT NULL DEFAULT 'OPEN',
        acked_by TEXT, acked_at TEXT, escalated_at TEXT, resolved_at TEXT, resolved_by TEXT, note TEXT);
    CREATE INDEX IF NOT EXISTS i_inc ON incidents(city_id,status);""",
    3: """ALTER TABLE users ADD COLUMN totp TEXT; ALTER TABLE users ADD COLUMN totp_on INT NOT NULL DEFAULT 0; ALTER TABLE users ADD COLUMN totp_step INT NOT NULL DEFAULT 0;""",
    4: """ALTER TABLE users ADD COLUMN email TEXT; ALTER TABLE users ADD COLUMN full_name TEXT; ALTER TABLE users ADD COLUMN org TEXT; ALTER TABLE users ADD COLUMN requested_role TEXT;
    CREATE UNIQUE INDEX IF NOT EXISTS i_user_email ON users(email) WHERE email IS NOT NULL;""",
    5: """CREATE TABLE IF NOT EXISTS citizen_reports(id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, city_id TEXT, ward INT, kind TEXT, note TEXT);
    CREATE TABLE IF NOT EXISTS action_items(id INTEGER PRIMARY KEY AUTOINCREMENT, city_id TEXT, created TEXT, title TEXT, owner TEXT, lead_days INT, status TEXT, expected_gain_days INT, outcome TEXT, observed_gain_days INT, closed TEXT);
    CREATE TABLE IF NOT EXISTS forecast_ledger(id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, payload TEXT, prev TEXT, hash TEXT);
    CREATE TABLE IF NOT EXISTS ap_reservoirs(date TEXT,city_id TEXT,slug TEXT,name TEXT,cap_tmc REAL,stor_tmc REAL,pct REAL,src TEXT,fetched_at TEXT,PRIMARY KEY(date,city_id,slug));""",
    6: """CREATE TABLE IF NOT EXISTS agent_runs(id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, trigger TEXT, mode TEXT, status TEXT, summary TEXT, findings TEXT, trace TEXT, note TEXT, ms INT, proposals INT);
    CREATE TABLE IF NOT EXISTS agent_proposals(id INTEGER PRIMARY KEY AUTOINCREMENT, run_id INT, ts TEXT, city_id TEXT, kind TEXT, severity TEXT, title TEXT, body_en TEXT, body_te TEXT, payload TEXT, status TEXT NOT NULL DEFAULT 'pending',
        decided_by TEXT, decided_at TEXT, decision_note TEXT, executed_at TEXT, result TEXT, dedupe TEXT);
    CREATE INDEX IF NOT EXISTS i_prop ON agent_proposals(status, city_id);
    CREATE TABLE IF NOT EXISTS agent_state(key TEXT PRIMARY KEY, value TEXT);
    CREATE TABLE IF NOT EXISTS agent_predictions(id INTEGER PRIMARY KEY AUTOINCREMENT, run_id INT, ts TEXT, city_id TEXT, level_pct REAL, predicted_days INT, due TEXT, checked_at TEXT, observed_level_pct REAL, modeled_level_pct REAL, error_pts REAL, verdict TEXT);
    CREATE TABLE IF NOT EXISTS public_notices(id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, city_id TEXT, severity TEXT, text_en TEXT, text_te TEXT, approved_by TEXT, proposal_id INT, expires TEXT);""",
    7: """ALTER TABLE agent_proposals ADD COLUMN verified INT; ALTER TABLE agent_proposals ADD COLUMN auto INT NOT NULL DEFAULT 0; ALTER TABLE agent_proposals ADD COLUMN held_reason TEXT;""",
}
def _migrate(c):
    c.execute("CREATE TABLE IF NOT EXISTS schema_migrations(version INT PRIMARY KEY, applied_at TEXT)")
    done = {r[0] for r in c.execute("SELECT version FROM schema_migrations")}
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    if 1 not in done: c.execute("INSERT INTO schema_migrations VALUES(1,?)", (now,))      # 1 = the original baseline tables above
    for v in sorted(MIGRATIONS):
        if v not in done: c.executescript(MIGRATIONS[v]); c.execute("INSERT INTO schema_migrations VALUES(?,?)", (v, now))
    c.commit()
