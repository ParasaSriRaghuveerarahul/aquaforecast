import json, datetime as dt, pytest
from tests.test_security import enforced, login, anon, M, conn, TestClient, PW
from app import watch, agent, alerts, auth
from app.db import LOCK
H = {"X-Requested-With": "AQUAFORECAST"}
@pytest.fixture(autouse=True)
def clean(enforced, monkeypatch):
    with LOCK: conn().executescript("DELETE FROM agent_runs; DELETE FROM agent_proposals; DELETE FROM agent_state; DELETE FROM agent_predictions; DELETE FROM public_notices; DELETE FROM action_items;"); conn().commit()
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False); monkeypatch.setenv("AQUA_AGENT_SCHEDULE", "1"); monkeypatch.setenv("AQUA_NOTION_TOKEN", "")
    watch._set("autonomy", "supervised")                                                           # the original tests describe the supervised policy; the other policies have their own tests
def _obs(city, pct, date=None):
    with LOCK: conn().execute("INSERT OR REPLACE INTO reservoir_observations VALUES(?,?,?,?,?)", (city, "ALL", date or dt.date.today().isoformat(), pct, "t")); conn().commit()
def _kinds(): return [(r["city_id"], r["kind"]) for r in conn().execute("SELECT city_id,kind FROM agent_proposals").fetchall()]
def test_run_proposes_for_watch_city_not_for_normal_and_keeps_a_trace():
    r = watch.run_once("manual"); assert r["mode"] == "rules"
    k = _kinds(); assert ("nlr", "advisory") in k and not any(c == "vsk" for c, _ in k)            # Nellore is WATCH, Visakhapatnam (93.7%) is NORMAL
    t = json.loads(conn().execute("SELECT trace FROM agent_runs").fetchone()[0]); steps = {x["step"] for x in t}
    assert {"observe", "investigate", "decide"} <= steps and any(x.get("tool") == "model_trust" for x in t)
    p = conn().execute("SELECT * FROM agent_proposals WHERE kind='advisory' AND city_id='nlr'").fetchone(); assert "UNVALIDATED" in watch.agent.rules_answer("is the model accurate?", "nlr")["answer"] and "indicative" in p["body_en"] and "అంచనా" in p["body_te"] and p["status"] == "pending"
def test_second_run_does_not_duplicate():
    watch.run_once(); n1 = conn().execute("SELECT COUNT(*) FROM agent_proposals").fetchone()[0]; watch.run_once(); n2 = conn().execute("SELECT COUNT(*) FROM agent_proposals").fetchone()[0]
    assert n1 > 0 and n2 == n1
def test_critical_city_gets_escalation_and_action_proposals():
    _obs("tpt", 12.0); watch.run_once(); k = _kinds(); assert ("tpt", "escalation") in k and ("tpt", "advisory") in k
    e = conn().execute("SELECT * FROM agent_proposals WHERE city_id='tpt' AND kind='escalation'").fetchone(); assert e["severity"] in ("HIGH RISK", "CRITICAL") and "not yet validated" in e["body_en"]
def test_kill_switch_stops_runs_and_only_admin_can_flip_it():
    a, _ = login("admin1"); o, _ = login("off1"); assert o.post("/api/watch/enabled", json={"enabled": False}, headers=H).status_code == 403
    assert a.post("/api/watch/enabled", json={"enabled": False}, headers=H).status_code == 200 and o.post("/api/watch/run", headers=H).status_code == 423 and watch.scheduled() == "OFF"
    assert o.get("/api/watch/status").json()["enabled"] is False
    assert a.post("/api/watch/enabled", json={"enabled": True}, headers=H).status_code == 200 and o.post("/api/watch/run", headers=H).status_code == 200
def test_roles_viewer_reads_officer_decides_anon_blocked():
    o, _ = login("off1"); v, _ = login("view1"); assert o.post("/api/watch/run", headers=H).status_code == 200
    pid = v.get("/api/watch/proposals").json()["proposals"][0]["id"]
    assert v.post("/api/watch/run", headers=H).status_code == 403 and v.post(f"/api/watch/proposals/{pid}/approve", json={}, headers=H).status_code == 403
    for path in ("/api/watch/status", "/api/watch/proposals", "/api/watch/runs", "/api/watch/outcomes"): assert anon.get(path).status_code == 401, path
    assert anon.post("/api/watch/run").status_code in (401, 403) and anon.get("/api/public/notices").status_code == 200
def test_approve_advisory_publishes_reject_does_not_and_no_double_decision():
    o, _ = login("off1"); o.post("/api/watch/run", headers=H); ps = o.get("/api/watch/proposals").json()["proposals"]; adv = next(p for p in ps if p["kind"] == "advisory")
    assert anon.get("/api/public/notices").json()["notices"] == []                                  # nothing is public before a human approves
    r = o.post(f"/api/watch/proposals/{adv['id']}/approve", json={"note": "ok"}, headers=H); assert r.status_code == 200 and r.json()["status"] == "executed"
    n = anon.get("/api/public/notices").json()["notices"]; assert len(n) == 1 and n[0]["city_id"] == adv["city_id"] and "అంచనా" in n[0]["text_te"]
    assert o.post(f"/api/watch/proposals/{adv['id']}/approve", json={}, headers=H).status_code == 409
    br = next(p for p in ps if p["kind"] == "brief"); assert o.post(f"/api/watch/proposals/{br['id']}/reject", json={"note": "not needed"}, headers=H).json()["status"] == "rejected"
    assert o.post("/api/watch/proposals/99999/approve", json={}, headers=H).status_code == 404
def test_approved_escalation_goes_through_the_allowlisted_sender_only_after_approval(monkeypatch):
    _obs("tpt", 12.0); sent = []; monkeypatch.setattr(alerts, "send_one", lambda to, text: (sent.append(text) or (True, "dry-run")))
    o, _ = login("off1"); o.post("/api/watch/run", headers=H); esc = next(p for p in o.get("/api/watch/proposals").json()["proposals"] if p["kind"] == "escalation")
    assert all("need a human decision" in t for t in sent) and not any("days to failure" in t for t in sent)                 # before approval only the nudge went out, never the alert itself
    assert o.post(f"/api/watch/proposals/{esc['id']}/approve", json={}, headers=H).json()["status"] == "executed" and any("CRITICAL for Tirupati" in t and "days to failure" in t for t in sent)
def test_approved_action_lands_in_the_tracker_with_its_lead_time():
    _obs("tpt", 24.0)                                                                                 # 32 days: recycling (28-day lead) must start within 4 days
    o, _ = login("off1"); o.post("/api/watch/run", headers=H); act = [p for p in o.get("/api/watch/proposals").json()["proposals"] if p["kind"] == "action" and p["city_id"] == "tpt"]
    assert act and "Recycling" in act[0]["title"] and act[0]["payload"]["lead_days"] == 28
    assert o.post(f"/api/watch/proposals/{act[0]['id']}/approve", json={}, headers=H).json()["status"] == "executed"
    it = next(i for i in o.get("/api/cities/tpt/actions").json()["items"] if "Water Watch agent" in i["owner"]); assert it["lead_days"] == 28 and it["status"] == "todo" and "Recycling" in it["title"]
def test_unknown_action_kind_is_refused_not_executed():
    with LOCK: conn().execute("INSERT INTO agent_proposals(run_id,ts,city_id,kind,severity,title,body_en,body_te,payload,status,dedupe) VALUES(1,?,?,?,?,?,?,?,?,?,?)", (watch._iso(), "vsk", "delete_database", "WATCH", "evil", "x", "", "{}", "pending", "k")); conn().commit()
    pid = conn().execute("SELECT id FROM agent_proposals WHERE kind='delete_database'").fetchone()[0]; r = watch.decide(pid, True, "off1")
    assert r["status"] == "failed" and "not an allowed action" in r["result"] and conn().execute("SELECT COUNT(*) FROM users").fetchone()[0] >= 4
def test_escalation_send_limit(monkeypatch):
    monkeypatch.setattr(alerts, "send_one", lambda to, text: (True, "dry-run")); ids = []
    with LOCK:
        for i in range(7): ids.append(conn().execute("INSERT INTO agent_proposals(run_id,ts,city_id,kind,severity,title,body_en,body_te,payload,status,dedupe) VALUES(1,?,?,?,?,?,?,?,?,'pending',?)", (watch._iso(), "tpt", "escalation", "CRITICAL", f"e{i}", "msg", "", "{}", f"d{i}")).lastrowid)
        conn().commit()
    res = [watch.decide(i, True, "off1")["status"] for i in ids]; assert res.count("executed") == 5 and res.count("failed") == 2
def test_old_pending_proposals_expire():
    old = (watch._now() - dt.timedelta(days=9)).isoformat(timespec="seconds")
    with LOCK: conn().execute("INSERT INTO agent_proposals(run_id,ts,city_id,kind,severity,title,body_en,body_te,payload,status,dedupe) VALUES(1,?,?,?,?,?,?,?,?,'pending',?)", (old, "vsk", "data", "WATCH", "old", "x", "", "{}", "z")); conn().commit()
    watch.run_once(); assert conn().execute("SELECT status FROM agent_proposals WHERE title='old'").fetchone()[0] == "expired"
def test_outcome_checker_verdicts():
    made = (dt.date.today() - dt.timedelta(days=15)).isoformat(); due = (dt.date.today() - dt.timedelta(days=1)).isoformat()
    with LOCK:
        for city, lvl in (("kak", 50.0), ("rjy", 50.0), ("amr", 50.0)): conn().execute("INSERT INTO agent_predictions(run_id,ts,city_id,level_pct,predicted_days,due) VALUES(1,?,?,?,?,?)", (made + "T00:00:00+00:00", city, lvl, 60, due))
        conn().commit()
    p = watch.E.params(watch.CITIES["kak"], "now"); p["r0"] = .5; model = watch.E.simulate(watch.CITIES["kak"], p)["reserve_pct"][14]
    _obs("kak", round(model, 1), due); _obs("rjy", round(model, 1) + 20, due)                           # kak matches the model, rjy fell far less than modeled; amr has no reading
    r = watch.check_outcomes(); assert r["checked"] == 2
    v = {x["city_id"]: x["verdict"] for x in conn().execute("SELECT city_id,verdict FROM agent_predictions").fetchall()}; assert v["kak"] == "CLOSE" and v["rjy"] == "MODEL TOO PESSIMISTIC" and v["amr"] is None
    watch.check_outcomes(today=dt.date.today() + dt.timedelta(days=10)); assert conn().execute("SELECT verdict FROM agent_predictions WHERE city_id='amr'").fetchone()[0] == "NO DATA"
    sb = login("view1")[0].get("/api/watch/outcomes").json(); assert sb["checked"] == 2 and sb["verdicts"]["CLOSE"] == 1
def test_llm_note_is_optional_and_never_creates_proposals(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "t"); monkeypatch.setattr(agent, "_post", lambda b: dict(content=[dict(type="text", text="Nellore needs attention; the model is UNVALIDATED.")]))
    r = watch.run_once(); assert r["mode"] == "llm" and "UNVALIDATED" in r["note"]; n = conn().execute("SELECT COUNT(*) FROM agent_proposals").fetchone()[0]
    with LOCK: conn().executescript("DELETE FROM agent_proposals; DELETE FROM agent_state;"); conn().commit()
    monkeypatch.setattr(agent, "_post", lambda b: (_ for _ in ()).throw(OSError("down"))); r2 = watch.run_once(); assert r2["mode"] == "rules" and conn().execute("SELECT COUNT(*) FROM agent_proposals").fetchone()[0] == n
def test_scheduler_runs_when_due_or_new_reading_and_skips_otherwise(monkeypatch):
    assert watch.scheduled() == "RAN" and watch.scheduled() == "SKIPPED"
    watch._set("last_run", (watch._now() - dt.timedelta(minutes=5)).isoformat(timespec="seconds")); _obs("kak", 55.0)
    with LOCK: conn().execute("UPDATE reservoir_observations SET uploaded_at=? WHERE city_id='kak'", (watch._iso(),)); conn().commit()
    assert watch.scheduled() == "RAN" and conn().execute("SELECT trigger FROM agent_runs ORDER BY id DESC LIMIT 1").fetchone()[0] == "event"
    monkeypatch.setenv("AQUA_AGENT_SCHEDULE", "0"); assert watch.scheduled() == "OFF"
def test_concurrent_run_is_refused():
    assert watch._RUN.acquire(False)
    try:
        with pytest.raises(RuntimeError): watch.run_once()
        assert login("off1")[0].post("/api/watch/run", headers=H).status_code == 409
    finally: watch._RUN.release()

def test_staff_nudge_only_for_serious_cases_once_per_two_hours_and_can_be_switched_off(monkeypatch):
    sent = []; monkeypatch.setattr(alerts, "send_one", lambda to, text: (sent.append(text) or (True, "dry-run")))
    watch.run_once(); assert sent == []                                                              # Nellore is only WATCH: no nudge
    _obs("tpt", 12.0); watch.run_once(); assert len(sent) >= 1 and "Tirupati CRITICAL" in sent[0] and "Nothing public is published until a person approves" in sent[0]
    n = len(sent); with_lock = LOCK
    with LOCK: conn().execute("DELETE FROM agent_proposals"); conn().commit()
    watch.run_once(); assert len(sent) == n                                                          # second nudge within 2 hours is skipped
    watch._set("last_notify", (watch._now() - dt.timedelta(hours=3)).isoformat(timespec="seconds"))
    with LOCK: conn().execute("DELETE FROM agent_proposals"); conn().commit()
    monkeypatch.setenv("AQUA_AGENT_NOTIFY", "0"); watch.run_once(); assert len(sent) == n
