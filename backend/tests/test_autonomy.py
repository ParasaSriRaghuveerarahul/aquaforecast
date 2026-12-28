"""The agent creates its own tasks and, depending on the autonomy level an administrator chose, executes them: policy, guards, verification, stand-down, undo and the kill switch."""
import json, datetime as dt, pytest
from tests.test_security import enforced, login, anon, M, conn, TestClient
from tests.test_watch import clean, _obs, H            # clean = enforced fixture + empty agent tables + supervised default
from app import watch, alerts, apres
from app.db import LOCK
@pytest.fixture
def sent(monkeypatch):
    out = []; monkeypatch.setattr(alerts, "send_one", lambda to, text: (out.append(text) or (True, "dry-run"))); return out
def _set(level, allow=None):
    watch._set("autonomy", level)
    if allow is not None: watch._set("allow_unvalidated_public", "1" if allow else "0")
def _status(kind=None, city=None):
    q = "SELECT id,kind,status,city_id,auto,verified,held_reason,result,decided_by FROM agent_proposals" + (" WHERE kind=?" if kind else "") + (" AND city_id=?" if city else "")
    a = tuple(x for x in (kind, city) if x); return [dict(r) for r in conn().execute(q, a).fetchall()]
def test_supervised_executes_nothing_by_itself(sent):
    _set("supervised"); _obs("tpt", 12.0); r = watch.run_once(); assert r["executed"] == 0 and r["waiting"] == r["proposals"] > 0 and all(p["status"] == "pending" for p in _status())
def test_assisted_runs_internal_tasks_but_holds_public_advisories(sent):
    _set("assisted"); _obs("tpt", 24.0); r = watch.run_once(); assert r["autonomy"] == "assisted" and r["executed"] >= 2
    act = _status("action", "tpt"); assert act and act[0]["status"] == "executed" and act[0]["auto"] == 1 and act[0]["verified"] == 1 and act[0]["decided_by"] == "agent:assisted"
    assert _status("brief", "tpt")[0]["status"] == "executed" and _status("advisory", "tpt")[0]["status"] == "pending"                              # the public notice still needs a person
    o, _ = login("off1"); it = [i for i in o.get("/api/cities/tpt/actions").json()["items"] if "Water Watch agent (automatic)" in i["owner"]]; assert it and "Recycling" in it[0]["title"] and it[0]["lead_days"] == 28
    assert anon.get("/api/public/notices").json()["notices"] == [] and "executed automatically" in r["summary"]
    assert any("Done automatically" in t and "Tirupati action" in t for t in sent)                                                                  # staff were told what the agent did
def test_assisted_sends_the_staff_alert_by_itself_when_critical(sent):
    _set("assisted"); _obs("tpt", 12.0); r = watch.run_once(); e = _status("escalation", "tpt")[0]; assert e["status"] == "executed" and e["verified"] == 1 and any("CRITICAL for Tirupati" in t and "days to failure" in t for t in sent)
    assert _status("advisory", "tpt")[0]["status"] == "pending" and r["waiting"] >= 1
def test_autonomous_still_holds_a_public_advisory_while_the_model_is_unvalidated(sent):
    _set("autonomous", False); _obs("tpt", 12.0); r = watch.run_once(); a = _status("advisory", "tpt")[0]
    assert a["status"] == "pending" and "not validated" in a["held_reason"] and anon.get("/api/public/notices").json()["notices"] == []
    t = json.loads(conn().execute("SELECT trace FROM agent_runs ORDER BY id DESC").fetchone()[0]); assert any(x["step"] == "guard" and "held for a human" in x["detail"] for x in t)
    assert _status("escalation", "tpt")[0]["status"] == "executed"                                                                                    # internal work still ran by itself
def test_admin_can_knowingly_allow_automatic_public_advisories_but_only_with_a_fresh_official_reading(sent):
    a, _ = login("admin1"); r = a.post("/api/watch/autonomy", json={"level": "autonomous", "allow_unvalidated_public": True}, headers=H); assert r.status_code == 200 and r.json()["policy"]["advisory"] == "auto"
    _obs("tpt", 12.0); watch.run_once(); adv = _status("advisory", "tpt")[0]; assert adv["status"] == "executed" and adv["auto"] == 1 and adv["verified"] == 1 and adv["decided_by"] == "agent:autonomous"
    n = anon.get("/api/public/notices").json()["notices"]; assert len(n) == 1 and n[0]["city_id"] == "tpt" and "indicative" in n[0]["text_en"] and "అంచనా" in n[0]["text_te"]
    with LOCK: conn().executescript("DELETE FROM agent_proposals; DELETE FROM public_notices; DELETE FROM agent_state WHERE key LIKE 'snap:%';"); conn().commit()
    old = (dt.date.today() - dt.timedelta(days=20)).isoformat(); _set("autonomous", True)
    with LOCK: conn().execute("DELETE FROM reservoir_observations WHERE city_id='tpt'"); conn().commit()
    _obs("tpt", 12.0, old); watch.run_once(); adv = _status("advisory", "tpt")[0]; assert adv["status"] == "pending" and "fresh official reading" in adv["held_reason"]
def test_daily_cap_limits_how_much_the_agent_does_by_itself(sent, monkeypatch):
    monkeypatch.setenv("AQUA_AGENT_AUTO_MAX_PER_DAY", "1"); _set("autonomous", True); _obs("tpt", 12.0); r = watch.run_once()
    rows = _status(); assert sum(1 for p in rows if p["status"] == "executed") == 1 and any("daily limit of 1" in (p["held_reason"] or "") for p in rows)
def test_stand_down_withdraws_the_notice_and_clears_waiting_tasks_when_the_city_recovers(sent):
    _set("autonomous", True); _obs("tpt", 12.0); watch.run_once(); assert len(anon.get("/api/public/notices").json()["notices"]) == 1
    with LOCK: conn().execute("DELETE FROM reservoir_observations WHERE city_id='tpt'"); conn().commit()
    _obs("tpt", 85.0); r = watch.run_once(); s = _status("standdown", "tpt")[0]; assert s["status"] == "executed" and s["verified"] == 1 and "withdrew 1 public notice" in s["result"]
    assert anon.get("/api/public/notices").json()["notices"] == [] and not any(p["status"] == "pending" and p["city_id"] == "tpt" for p in _status())
    n = len(_status()); watch.run_once(); assert len(_status()) == n                                                                                   # nothing left to stand down: no new tasks
def test_undo_reverses_what_can_be_reversed_and_refuses_the_rest(sent):
    _set("autonomous", True); _obs("tpt", 24.0); watch.run_once(); o, _ = login("off1")
    adv, act = _status("advisory", "tpt")[0], _status("action", "tpt")[0]; assert adv["status"] == "executed" and act["status"] == "executed"
    assert o.post(f"/api/watch/proposals/{adv['id']}/undo", headers=H).json()["status"] == "undone" and anon.get("/api/public/notices").json()["notices"] == []
    assert o.post(f"/api/watch/proposals/{adv['id']}/undo", headers=H).status_code == 409                                                               # already undone
    assert o.post(f"/api/watch/proposals/{act['id']}/undo", headers=H).json()["status"] == "undone" and not [i for i in o.get("/api/cities/tpt/actions").json()["items"] if "Water Watch" in i["owner"]]
    with LOCK: conn().executescript("DELETE FROM agent_proposals; DELETE FROM agent_state WHERE key LIKE 'snap:%';"); conn().commit()
    _obs("tpt", 12.0); watch.run_once(); esc = _status("escalation", "tpt")[0]; assert o.post(f"/api/watch/proposals/{esc['id']}/undo", headers=H).status_code == 409 and "cannot be recalled" in o.post(f"/api/watch/proposals/{esc['id']}/undo", headers=H).json()["detail"]
    assert o.post("/api/watch/proposals/99999/undo", headers=H).status_code == 404 and login("view1")[0].post(f"/api/watch/proposals/{esc['id']}/undo", headers=H).status_code == 403
def test_undo_of_an_action_already_started_is_refused(sent):
    _set("assisted"); _obs("tpt", 24.0); watch.run_once(); o, _ = login("off1"); act = _status("action", "tpt")[0]; item = next(i for i in o.get("/api/cities/tpt/actions").json()["items"] if "Water Watch" in i["owner"])
    assert o.post(f"/api/actions/{item['id']}/status", json={"status": "doing"}, headers=H).status_code == 200
    r = o.post(f"/api/watch/proposals/{act['id']}/undo", headers=H); assert r.status_code == 409 and "already started" in r.json()["detail"]
def test_data_task_really_rereads_the_reservoir_sources_and_a_failure_can_be_retried(sent, monkeypatch):
    _set("assisted"); calls = []; res = {"v": "UPDATED"}; monkeypatch.setattr(apres, "check", lambda cities=None, force=False: (calls.append((cities, force)) or res["v"]))
    old = (dt.date.today() - dt.timedelta(days=20)).isoformat(); _obs("tpt", 24.0, old); watch.run_once(); d = _status("data", "tpt")[0]
    assert calls == [({"tpt"}, True)] and d["status"] == "executed" and "UPDATED" in d["result"] and d["verified"] == 1
    with LOCK: conn().executescript("DELETE FROM agent_proposals; DELETE FROM agent_state WHERE key LIKE 'snap:%';"); conn().commit()
    res["v"] = "FAILED"; watch.run_once(); d = _status("data", "tpt")[0]; assert d["status"] == "failed" and "could not read" in d["result"]
    res["v"] = "UPDATED"; watch.run_once(); assert sorted(p["status"] for p in _status("data", "tpt")) == ["executed", "failed"]                         # a failed task does not block the retry
def test_unverifiable_result_is_flagged_in_the_run(sent, monkeypatch):
    _set("assisted"); monkeypatch.setattr(watch, "_verify", lambda p: (False, "simulated mismatch")); _obs("tpt", 24.0); r = watch.run_once()
    assert "could not be verified" in r["summary"] and any(p["verified"] == 0 for p in _status() if p["status"] == "executed")
    t = json.loads(conn().execute("SELECT trace FROM agent_runs ORDER BY id DESC").fetchone()[0]); assert any(x["step"] == "verify" and "NOT verified" in x["detail"] for x in t)
def test_autonomy_setting_is_admin_only_validated_audited_and_persisted(sent):
    a, _ = login("admin1"); o, _ = login("off1")
    assert o.post("/api/watch/autonomy", json={"level": "autonomous"}, headers=H).status_code == 403 and anon.post("/api/watch/autonomy", json={"level": "autonomous"}).status_code in (401, 403)
    assert a.post("/api/watch/autonomy", json={"level": "reckless"}, headers=H).status_code == 422
    assert a.post("/api/watch/autonomy", json={"level": "supervised"}, headers=H).status_code == 200 and o.get("/api/watch/status").json()["autonomy"] == "supervised" and o.get("/api/watch/status").json()["policy"]["action"] == "approve"
    assert a.post("/api/watch/autonomy", json={"level": "assisted"}, headers=H).json()["policy"]["action"] == "auto" and "Assisted" in o.get("/api/watch/status").json()["rules"]
    assert any("agent autonomy -> assisted" in (r["detail"] or "") for r in conn().execute("SELECT detail FROM audit_log").fetchall())
def test_kill_switch_stops_automatic_execution_too(sent):
    _set("autonomous", True); a, _ = login("admin1"); o, _ = login("off1"); a.post("/api/watch/enabled", json={"enabled": False}, headers=H); _obs("tpt", 12.0)
    assert o.post("/api/watch/run", headers=H).status_code == 423 and watch.scheduled() == "OFF" and _status() == [] and sent == []
def test_default_level_is_assisted_when_nothing_is_set(monkeypatch):
    with LOCK: conn().execute("DELETE FROM agent_state WHERE key='autonomy'"); conn().commit()
    monkeypatch.delenv("AQUA_AGENT_AUTONOMY", raising=False); assert watch.autonomy() == "assisted"
    monkeypatch.setenv("AQUA_AGENT_AUTONOMY", "autonomous"); assert watch.autonomy() == "autonomous"; monkeypatch.setenv("AQUA_AGENT_AUTONOMY", "nonsense"); assert watch.autonomy() == "assisted"
def test_a_data_refresh_that_keeps_failing_stops_after_three_tries_in_a_day(sent, monkeypatch):
    _set("assisted"); monkeypatch.setattr(apres, "check", lambda cities=None, force=False: "FAILED"); old = (dt.date.today() - dt.timedelta(days=20)).isoformat(); _obs("tpt", 24.0, old)
    for _ in range(5):
        with LOCK: conn().execute("DELETE FROM agent_state WHERE key LIKE 'snap:%'"); conn().commit()
        watch.run_once()
    assert sum(1 for p in _status("data", "tpt") if p["status"] == "failed") == 3
    t = json.loads(conn().execute("SELECT trace FROM agent_runs ORDER BY id DESC").fetchone()[0]); assert any("failed 3 times in 24 h" in x["detail"] for x in t)
