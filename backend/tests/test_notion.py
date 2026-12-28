"""The optional Notion mirror: opt-in, privacy-preserving, never breaks a request, and covers sign-in/up/out, AI Analyst, Water Watch runs and tasks, approvals, undo, the kill switch and autonomy changes."""
import json, queue, threading, time, urllib.error, io
import pytest
from tests.test_security import enforced, login, anon, M, conn, TestClient, PW
from tests.test_watch import _obs, H
from app import notion_sync as N, watch, alerts
from app.db import LOCK
@pytest.fixture
def mirror(enforced, monkeypatch):
    monkeypatch.setenv("AQUA_NOTION_TOKEN", "test-token"); monkeypatch.setenv("AQUA_NOTION_DATA_SOURCE_ID", "my-source"); monkeypatch.setenv("AQUA_NOTION_ACCOUNT_KEY", "key-123")
    monkeypatch.setattr(alerts, "send_one", lambda to, text: (True, "dry-run")); got = []; monkeypatch.setattr(N, "_deliver", lambda tok, pl: got.append(pl))
    with LOCK: conn().executescript("DELETE FROM agent_runs; DELETE FROM agent_proposals; DELETE FROM agent_state; DELETE FROM public_notices; DELETE FROM action_items;"); conn().commit()
    watch._set("autonomy", "supervised"); yield got
    N._pending.join()
def _flat(pl):
    out = {}
    for k, v in pl["properties"].items():
        out[k] = (v.get("select") or {}).get("name") or ((v.get("rich_text") or v.get("title") or [{}])[0].get("text", {}) or {}).get("content") or (v.get("date") or {}).get("start")
    return out
def _wait(got, n, t=4):
    end = time.time() + t
    while len(got) < n and time.time() < end: time.sleep(0.05)
    N._pending.join(); return [_flat(p) for p in got]
def test_is_a_no_op_without_a_token_or_without_a_data_source(monkeypatch):
    monkeypatch.setenv("AQUA_NOTION_TOKEN", ""); n = N._pending.qsize(); N.record("x", "Login Event"); assert N._pending.qsize() == n
    monkeypatch.setenv("AQUA_NOTION_TOKEN", "t"); monkeypatch.setenv("AQUA_NOTION_DATA_SOURCE_ID", ""); N.record("x", "Login Event"); assert N._pending.qsize() == n          # no built-in workspace id any more
    assert N.SOURCE == ""
def test_account_id_is_a_keyed_hash_never_the_username(monkeypatch):
    monkeypatch.setenv("AQUA_NOTION_ACCOUNT_KEY", "k1"); a = N.account_id("alice"); assert a and "alice" not in a and a == N.account_id("alice") and a != N.account_id("bob")
    monkeypatch.setenv("AQUA_NOTION_ACCOUNT_KEY", "k2"); assert N.account_id("alice") != a
    monkeypatch.delenv("AQUA_NOTION_ACCOUNT_KEY"); assert N.account_id("alice") is None
def test_payload_shape_and_environment_whitelist(mirror, monkeypatch):
    monkeypatch.setenv("AQUA_NOTION_ENV", "Production"); N.record("Hello", "Task", status="Done", reference="r1", summary="s" * 3000); got = _wait(mirror, 1)
    assert got[0]["Record"] == "Hello" and got[0]["Type"] == "Task" and got[0]["Status"] == "Done" and got[0]["Environment"] == "Production" and got[0]["External Reference ID"] == "r1" and len(got[0]["Summary"]) == 2000
    assert mirror[0]["parent"] == {"type": "data_source_id", "data_source_id": "my-source"}
    monkeypatch.setenv("AQUA_NOTION_ENV", "Evil"); N.record("again", "Task"); assert _wait(mirror, 2)[1]["Environment"] == "Development"
def test_sign_up_sign_in_and_sign_out_are_recorded_without_personal_data(mirror, monkeypatch):
    monkeypatch.setattr("app.auth._SIGNUPS", {}); c = TestClient(M.app)
    assert c.post("/api/auth/signup", json=dict(username="mirror01", password="Valid-pass-77", full_name="Secret Person", email="secret@example.org", organisation="Secret Org", requested_role="viewer")).status_code == 200
    c.post("/api/auth/logout", headers=H); assert TestClient(M.app).post("/api/auth/login", json=dict(username="mirror01", password="Wrong-pass-1")).status_code == 401
    ok = TestClient(M.app).post("/api/auth/login", json=dict(username="mirror01", password="Valid-pass-77")); assert ok.status_code == 200
    ev = _wait(mirror, 4); acts = [(e["Login Action"], e["Login Outcome"]) for e in ev]; assert ("Sign Up", "Succeeded") in acts and ("Sign In", "Failed") in acts and ("Sign In", "Succeeded") in acts and ("Sign Out", "Succeeded") in acts
    blob = json.dumps(mirror); assert not any(x in blob for x in ("mirror01", "Secret Person", "secret@example.org", "Secret Org", "Valid-pass", "Wrong-pass", "127.0.0.1", "testclient"))
    assert all(e.get("Account ID") for e in ev if e["Login Outcome"] == "Succeeded" and e["Login Action"] in ("Sign In", "Sign Up")) and not any(e.get("Account ID") for e in ev if e["Login Outcome"] == "Failed")
def test_ai_analyst_and_action_events_leave_out_the_content(mirror):
    o, _ = login("off1"); o.post("/api/agent/ask", json={"question": "SECRET question about Nellore?"}, headers=H)
    i = o.post("/api/cities/vsk/actions", json=dict(title="Start rainwater capture", owner="Private Person", lead_days=21), headers=H).json()["id"]
    o.post(f"/api/actions/{i}/status", json={"status": "doing"}, headers=H); o.post(f"/api/actions/{i}/outcome", json={"note": "PRIVATE outcome note", "observed_gain_days": 3}, headers=H)
    ev = _wait(mirror, 6); names = [e["Record"] for e in ev]; assert "AI Analyst run" in names and "Action created" in names and "Action status changed" in names and "Action outcome recorded" in names
    blob = json.dumps(mirror); assert not any(x in blob for x in ("SECRET question", "Private Person", "PRIVATE outcome", "rainwater"))
def test_water_watch_run_tasks_approvals_undo_kill_switch_and_autonomy_are_recorded(mirror):
    _obs("tpt", 12.0); o, _ = login("off1"); a, _ = login("admin1"); o.post("/api/watch/run", headers=H); ps = o.get("/api/watch/proposals").json()["proposals"]
    adv = next(p for p in ps if p["kind"] == "advisory"); brf = next(p for p in ps if p["kind"] == "brief"); o.post(f"/api/watch/proposals/{adv['id']}/approve", json={}, headers=H); o.post(f"/api/watch/proposals/{brf['id']}/reject", json={}, headers=H)
    o.post(f"/api/watch/proposals/{adv['id']}/undo", headers=H); a.post("/api/watch/autonomy", json={"level": "assisted"}, headers=H); a.post("/api/watch/enabled", json={"enabled": False}, headers=H)
    ev = _wait(mirror, 9); names = [e["Record"] for e in ev]
    for want in ("Water Watch run", "Task executed", "Task rejected", "Task undone", "Water Watch autonomy: assisted", "Water Watch KILL SWITCH"): assert want in names, (want, names)
    run = next(e for e in ev if e["Record"] == "Water Watch run"); assert run["Status"] == "Done" and "autonomy: supervised" in run["Summary"] and run["Type"] == "AI Agent Run"
    ex = next(e for e in ev if e["Record"] == "Task executed"); assert ex["External Reference ID"] == f"proposal:{adv['id']}" and "by a person" in ex["Summary"] and "advisory for tpt" in ex["Summary"]
    assert "Public advisory" not in json.dumps(mirror) and "Tirupati" not in json.dumps(mirror)                                               # titles and texts of tasks are not copied
def test_automatic_tasks_are_marked_automatic_in_the_mirror(mirror):
    watch._set("autonomy", "assisted"); _obs("tpt", 24.0); watch.run_once(); ev = _wait(mirror, 3); auto = [e for e in ev if e["Record"] == "Task executed"]
    assert auto and all("(automatic)" in e["Summary"] for e in auto)
def test_a_failed_run_is_recorded_as_failed_and_still_raises(mirror, monkeypatch):
    monkeypatch.setattr(watch.agent, "run_tool", lambda *a, **k: (_ for _ in ()).throw(ValueError("boom")))
    with pytest.raises(ValueError): watch.run_once()
    r = _wait(mirror, 1)[0]; assert r["Record"] == "Water Watch run" and r["Status"] == "Failed" and r["Summary"] == "ValueError" and "boom" not in json.dumps(mirror)
def test_notion_trouble_never_breaks_a_request_and_later_events_still_flow(enforced, monkeypatch):
    monkeypatch.setenv("AQUA_NOTION_TOKEN", "t"); monkeypatch.setenv("AQUA_NOTION_DATA_SOURCE_ID", "s"); seen = []
    def flaky(tok, pl):
        seen.append(pl)
        if len(seen) == 1: raise RuntimeError("notion is down")
    monkeypatch.setattr(N, "_deliver", flaky); o, r = login("off1"); assert r.status_code == 200 and o.get("/api/watch/status").status_code == 200
    N.record("later", "Task"); end = time.time() + 4
    while len(seen) < 2 and time.time() < end: time.sleep(0.05)
    assert len(seen) >= 2
def test_a_full_queue_drops_events_instead_of_blocking(monkeypatch):
    monkeypatch.setenv("AQUA_NOTION_TOKEN", "t"); monkeypatch.setenv("AQUA_NOTION_DATA_SOURCE_ID", "s"); monkeypatch.setattr(N, "_pending", queue.Queue(maxsize=2))
    alive = threading.Thread(target=lambda: time.sleep(2), daemon=True); alive.start(); monkeypatch.setattr(N, "_worker", alive)
    t0 = time.time(); [N.record(f"e{i}", "Task") for i in range(5)]; assert N._pending.qsize() == 2 and time.time() - t0 < 1
def test_rate_limit_is_retried_but_other_errors_are_not(monkeypatch):
    calls = []; monkeypatch.setattr(N.time, "sleep", lambda s: calls.append(("sleep", s)))
    def opener(req, timeout=5):
        calls.append("try")
        if calls.count("try") == 1: raise urllib.error.HTTPError("u", 429, "rl", {"Retry-After": "2"}, io.BytesIO(b""))
        class R:
            def __enter__(s): return s
            def __exit__(s, *a): return False
        return R()
    monkeypatch.setattr(N.urllib.request, "urlopen", opener); N._deliver("t", {}); assert calls.count("try") == 2 and ("sleep", 2.0) in calls
    calls.clear(); monkeypatch.setattr(N.urllib.request, "urlopen", lambda req, timeout=5: (_ for _ in ()).throw(urllib.error.HTTPError("u", 400, "bad", {}, io.BytesIO(b"")))); N._deliver("t", {}); assert calls == []
    monkeypatch.setattr(N.urllib.request, "urlopen", lambda req, timeout=5: (_ for _ in ()).throw(TimeoutError())); N._deliver("t", {})                 # a timeout is never replayed
