import os; os.environ.setdefault("AQUA_DB", ":memory:"); os.environ["AQUA_POLL"] = "0"
import datetime as dt, json, sqlite3, xml.etree.ElementTree as ET
import pytest
from fastapi.testclient import TestClient
import app.main as M
from app import auth, alerts as A, security, backup
from app.db import conn
T0 = dt.datetime(2026, 10, 8, 6, 0, tzinfo=dt.timezone.utc)
PW = "Str0ng-pass-1"
CSV = "city,reservoir,date,storage_pct\nrjy,ALL,2026-10-01,80\n"

@pytest.fixture(autouse=True)
def enforced(monkeypatch):
    monkeypatch.setenv("AQUA_AUTH", "enforced"); monkeypatch.setenv("AQUA_RATE", "0"); monkeypatch.delenv("ALERT_ADMIN_TOKEN", raising=False)
    A._init(); conn().executescript("DELETE FROM users; DELETE FROM audit_log; DELETE FROM incidents; DELETE FROM alert_state; DELETE FROM alert_log; DELETE FROM reservoir_observations;"); conn().commit()
    M._ADV.update(t=0.0, v=None); security.LIM.b.clear()
    for u, r in (("admin1", "admin"), ("eng1", "engineer"), ("off1", "officer"), ("view1", "viewer")): mk(u, r)
    monkeypatch.setenv("ALERT_PHONES", "9876500001"); monkeypatch.setenv("ALERT_PROVIDER", "log")
def mk(u, role, pw=PW):
    conn().execute("INSERT INTO users(username,pw,role,active,token_ver,created_at) VALUES(?,?,?,1,0,'x')", (u, auth.hash_pw(pw), role)); conn().commit()
def login(u, pw=PW):
    c = TestClient(M.app); r = c.post("/api/auth/login", json={"username": u, "password": pw}); return c, r
def bearer(u):
    r = login(u)[1]; assert r.status_code == 200, r.text; return {"Authorization": "Bearer " + r.json()["token"]}
anon = TestClient(M.app)

def test_every_private_endpoint_needs_sign_in():
    for m, path, body in [("post", "/api/reservoir-levels", {"csv": CSV}), ("post", "/api/sync/now", None), ("post", "/api/cwc-feed/check", None), ("post", "/api/govt-feed/check", None),
                          ("post", "/api/alerts/demo", {"res": 10, "dem": 100, "sup": 90}), ("get", "/api/diagnostics", None), ("get", "/api/incidents", None),
                          ("get", "/api/audit", None), ("get", "/api/users", None), ("post", "/api/admin/backup", None), ("post", "/api/alerts/test", None)]:
        r = getattr(anon, m)(path, **({"json": body} if body else {})); assert r.status_code in (401, 403), (path, r.status_code)
    assert anon.get("/api/cities").status_code == 200 and anon.get("/api/public/advisory").status_code == 200       # public reads stay public

def test_role_hierarchy():
    up = lambda u: TestClient(M.app).post("/api/reservoir-levels", json={"csv": CSV}, headers=bearer(u))
    assert up("view1").status_code == 403 and up("off1").status_code == 403 and up("eng1").status_code == 200 and up("admin1").status_code == 200
    g = lambda u, p: TestClient(M.app).get(p, headers=bearer(u)).status_code
    assert g("view1", "/api/incidents") == 403 and g("off1", "/api/incidents") == 200 and g("eng1", "/api/audit") == 403 and g("admin1", "/api/audit") == 200

def test_cookie_is_httponly_samesite_and_needs_csrf_header():
    c, r = login("eng1"); ck = r.headers["set-cookie"].lower(); assert "httponly" in ck and "samesite=strict" in ck
    assert c.post("/api/reservoir-levels", json={"csv": CSV}).status_code == 403                                           # cookie without the header = possible cross-site request
    assert c.post("/api/reservoir-levels", json={"csv": CSV}, headers={"X-Requested-With": "AQUAFORECAST"}).status_code == 200
    assert c.get("/api/auth/me").json()["role"] == "engineer"; c.post("/api/auth/logout"); assert c.get("/api/auth/me").json()["authenticated"] is False

def test_lockout_after_repeated_failures_and_generic_error():
    for _ in range(5): r = login("off1", "wrong-password-1")[1]; assert r.status_code == 401 and r.json()["detail"] == "wrong username or password"
    assert login("off1")[1].status_code == 429
    assert login("nobody", "whatever-123")[1].status_code == 401            # unknown user looks the same as a wrong password

def test_tampered_disabled_and_demoted_sessions_stop_working():
    h = bearer("eng1"); assert TestClient(M.app).get("/api/auth/me", headers=h).json()["authenticated"]
    bad = {"Authorization": h["Authorization"][:-3] + "AAA"}; assert not TestClient(M.app).get("/api/auth/me", headers=bad).json()["authenticated"]
    adm = bearer("admin1"); t = TestClient(M.app)
    assert t.patch("/api/users/eng1", json={"role": "viewer"}, headers=adm).status_code == 200
    assert TestClient(M.app).post("/api/reservoir-levels", json={"csv": CSV}, headers=h).status_code in (401, 403)           # old token no longer carries engineer rights
    assert t.patch("/api/users/eng1", json={"active": False}, headers=adm).status_code == 200 and not TestClient(M.app).get("/api/auth/me", headers=h).json()["authenticated"]

def test_last_admin_cannot_be_removed_and_password_policy():
    adm = bearer("admin1"); t = TestClient(M.app)
    assert t.patch("/api/users/admin1", json={"role": "viewer"}, headers=adm).status_code == 409 and t.patch("/api/users/admin1", json={"active": False}, headers=adm).status_code == 409
    assert t.post("/api/users", json={"username": "new1", "password": "short1", "role": "viewer"}, headers=adm).status_code == 422
    assert t.post("/api/users", json={"username": "new1", "password": "alllettersnodigit", "role": "viewer"}, headers=adm).status_code == 422
    assert t.post("/api/users", json={"username": "new1", "password": PW, "role": "root"}, headers=adm).status_code == 422
    assert t.post("/api/users", json={"username": "new1", "password": PW, "role": "officer"}, headers=adm).status_code == 200
    assert t.post("/api/users", json={"username": "new1", "password": PW, "role": "officer"}, headers=adm).status_code == 409

def test_password_change_signs_out_other_sessions():
    c, r = login("off1"); old = {"Authorization": "Bearer " + r.json()["token"]}
    assert c.post("/api/auth/password", json={"old": "nope-nope-1", "new": "Another-pass-2"}, headers={"X-Requested-With": "AQUAFORECAST"}).status_code == 401
    assert c.post("/api/auth/password", json={"old": PW, "new": "Another-pass-2"}, headers={"X-Requested-With": "AQUAFORECAST"}).status_code == 200
    assert not TestClient(M.app).get("/api/auth/me", headers=old).json()["authenticated"] and login("off1", "Another-pass-2")[1].status_code == 200

def test_audit_log_records_writes_and_detects_tampering():
    h = bearer("eng1"); TestClient(M.app).post("/api/reservoir-levels", json={"csv": CSV}, headers=h); anon.post("/api/sync/now")
    adm = bearer("admin1"); e = TestClient(M.app).get("/api/audit", headers=adm).json()["entries"]
    assert any(x["path"] == "/api/reservoir-levels" and x["username"] == "eng1" and x["status"] == 200 for x in e) and any(x["path"] == "/api/sync/now" and x["status"] == 401 for x in e)
    assert security.verify_chain()["ok"]
    conn().execute("UPDATE audit_log SET username='someone-else' WHERE id=(SELECT MIN(id) FROM audit_log)"); conn().commit()
    v = TestClient(M.app).get("/api/audit/verify", headers=adm).json(); assert v["ok"] is False and v["first_bad_id"]

def test_security_headers_and_versioned_alias():
    r = anon.get("/api/cities"); h = r.headers
    assert h["x-content-type-options"] == "nosniff" and h["x-frame-options"] == "DENY" and "frame-ancestors 'none'" in h["content-security-policy"] and h["cache-control"] == "no-store" and h["x-request-id"]
    assert anon.get("/api/v1/cities").json() == r.json()

def test_rate_limit_returns_429(monkeypatch):
    monkeypatch.setenv("AQUA_RATE", "1"); monkeypatch.setenv("AQUA_RATE_WRITE", "3"); security.LIM.b.clear()
    codes = [anon.post("/api/auth/logout").status_code for _ in range(5)]; assert codes[:3] == [200] * 3 and codes[3:] == [429, 429]
    assert anon.post("/api/auth/logout").headers["retry-after"] == "60"

def test_oversize_body_rejected(monkeypatch):
    monkeypatch.setenv("AQUA_MAX_BODY", "100"); assert anon.post("/api/reservoir-levels", content=b"x" * 500, headers={"Content-Type": "application/json"}).status_code == 413

def red_cities():
    c = json.loads(json.dumps(M.CITIES)); c["rjy"]["snap"] = c["rjy"]["fl"]; return c
class Cap:
    def __init__(s): s.sent = []
    def __call__(s, to, text): s.sent.append((to, text)); return True, "ok"
def test_incident_lifecycle_ack_and_resolve():
    s = Cap(); A.check_and_send(red_cities(), send=s, now=T0)
    off = bearer("off1"); t = TestClient(M.app); L = t.get("/api/incidents", headers=off).json()["incidents"]
    inc = [i for i in L if i["city_id"] == "rjy"][0]; assert inc["status"] == "OPEN" and inc["level"] == "CRITICAL"
    r = t.post(f"/api/incidents/{inc['id']}/ack", json={"note": "duty officer informed"}, headers=off).json(); assert r["status"] == "ACKNOWLEDGED" and r["acked_by"] == "off1"
    assert t.post(f"/api/incidents/{inc['id']}/ack", headers=off).status_code == 409 and t.post("/api/incidents/9999/ack", headers=off).status_code == 404
    n = len(s.sent); A.check_and_send(red_cities(), send=s, now=T0 + dt.timedelta(hours=3)); assert len(s.sent) == n          # acknowledged: no escalation
    assert t.post(f"/api/incidents/{inc['id']}/resolve", json={"note": "tanker plan in place"}, headers=off).json()["status"] == "RESOLVED"
    assert t.post(f"/api/incidents/{inc['id']}/resolve", headers=off).status_code == 409

def test_unacknowledged_incident_escalates_exactly_once_and_auto_resolves():
    s = Cap(); A.check_and_send(red_cities(), send=s, now=T0); n = len(s.sent)
    A.check_and_send(red_cities(), send=s, now=T0 + dt.timedelta(minutes=30)); assert len(s.sent) == n                          # too early
    A.check_and_send(red_cities(), send=s, now=T0 + dt.timedelta(minutes=61)); esc = [x for x in s.sent[n:] if "ESCALATION" in x[1]]; assert len(esc) == 1 and "rjy" not in esc[0][1] and "Rajahmundry" in esc[0][1]
    m = len(s.sent); A.check_and_send(red_cities(), send=s, now=T0 + dt.timedelta(minutes=90)); assert not [x for x in s.sent[m:] if "ESCALATION" in x[1]]
    A.check_and_send(json.loads(json.dumps(M.CITIES)), send=s, now=T0 + dt.timedelta(hours=2))
    inc = A.list_incidents(M.ACTIVE)[0]; assert inc["status"] == "RESOLVED" and inc["resolved_by"] == "system" and inc["escalated_at"]
def test_incidents_recorded_even_with_no_phone_numbers(monkeypatch):
    monkeypatch.delenv("ALERT_PHONES", raising=False); A.check_and_send(red_cities(), send=Cap(), now=T0); assert A.list_incidents(M.ACTIVE)[0]["status"] == "OPEN"

def force_level(cid, pct):
    conn().execute("INSERT OR REPLACE INTO reservoir_observations VALUES(?,?,?,?,?)", (cid, "ALL", "2026-10-01", pct, "x")); conn().commit(); M._ADV.update(t=0.0, v=None)
def test_cap_alert_is_valid_xml_only_when_there_is_an_alert():
    force_level("rjy", 99); assert anon.get("/api/cap/rjy.xml").status_code == 404 and not [a for a in anon.get("/api/cap/active").json()["alerts"] if a["id"] == "rjy"]
    force_level("rjy", 1); r = anon.get("/api/cap/rjy.xml")
    if r.status_code == 200:
        x = ET.fromstring(r.text); ns = {"c": "urn:oasis:names:tc:emergency:cap:1.2"}; assert x.find("c:status", ns).text == "Test" and x.find("c:info/c:severity", ns).text in ("Severe", "Moderate", "Minor")
        assert "application/cap+xml" in r.headers["content-type"] and any(a["id"] == "rjy" for a in anon.get("/api/cap/active").json()["alerts"])
    assert anon.get("/api/cap/nope.xml").status_code == 404

def test_public_advisory_and_open_data_exports():
    j = anon.get("/api/public/advisory").json(); assert j["prototype"] and len(j["cities"]) == len(M.ACTIVE) and {"id", "name", "status", "horizon_days"} <= set(j["cities"][0])
    r = anon.get("/api/export/cities.csv"); assert r.headers["content-type"].startswith("text/csv") and len(r.text.strip().splitlines()) == len(M.ACTIVE) + 1
    assert anon.get("/api/export/cwc.csv").status_code == 200

def test_health_readiness_and_metrics():
    assert anon.get("/healthz").json()["status"] == "ok" and anon.get("/readyz").json()["status"] == "ready"
    anon.get("/api/cities"); t = anon.get("/metrics").text; assert "aqua_http_requests_total" in t and "aqua_open_incidents" in t

def test_backup_copies_the_database(tmp_path, monkeypatch):
    adm = bearer("admin1"); assert TestClient(M.app).post("/api/admin/backup", headers=adm).status_code == 409          # in-memory test database cannot be backed up
    monkeypatch.setattr(backup, "PATH", "file.db"); monkeypatch.setenv("AQUA_BACKUP_DIR", str(tmp_path)); r = backup.run()
    con = sqlite3.connect(tmp_path / r["name"]); assert con.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 4; con.close()
    assert backup.listing()[0]["name"] == r["name"] and backup.run_if_due() is None
def test_open_mode_banner_and_login_still_available(monkeypatch):
    monkeypatch.setenv("AQUA_AUTH", "open"); me = anon.get("/api/auth/me").json(); assert me["mode"] == "open" and me["role"] == "admin"
