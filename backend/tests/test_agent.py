import os; os.environ.setdefault("AQUA_DB", ":memory:"); os.environ["AQUA_POLL"] = "0"; os.environ.pop("ANTHROPIC_API_KEY", None)
import json, pytest
from fastapi.testclient import TestClient
import app.main as M
from app import agent, gate, assim, extras
from app.db import conn, LOCK
cl = TestClient(M.app)
def test_rules_agent_routes_questions_to_tools_and_states_trust():
    cases = {"How many days does Vizag have in a drought?": "city_status", "How much must Nellore cut demand to last 90 days?": "stretch_plan", "Which input should we verify first for Anantapur?": "sensitivity",
             "When must we start a new source in Guntur?": "deadlines", "What if rain falls 50% and demand rises 30%?": "state_stress", "Which wards of Kakinada are worst?": "ward_risk", "How fresh is the data?": "data_status", "Is the model accurate?": "model_trust"}
    for q, tool in cases.items():
        r = cl.post("/api/agent/ask", json={"question": q}).json(); assert r["mode"] == "rules" and r["tool_calls"][0]["tool"] == tool, (q, r)
        assert "UNVALIDATED" in r["answer"] or tool == "data_status" and "UNVALIDATED" in r["answer"]
    r = cl.post("/api/agent/ask", json={"question": "hello there"}).json(); assert r["tool_calls"] == [] and "Which city" in r["answer"]
def test_agent_numbers_come_from_tools_only():
    r = cl.post("/api/agent/ask", json={"question": "How many days does Nellore have?"}).json(); res = r["tool_calls"][0]["result"]
    assert str(res["days_to_failure"]) in r["answer"] and f"{res['level_now_pct']}%" in r["answer"]
def test_input_limits_and_status():
    assert cl.post("/api/agent/ask", json={"question": "x" * 600}).status_code == 422 and cl.post("/api/agent/ask", json={"question": "a"}).status_code == 422
    s = cl.get("/api/agent/status").json(); assert s["mode"] == "rules" and s["can_change_data"] is False and "city_status" in s["tools"]
def test_llm_mode_runs_tools_and_falls_back(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test"); calls = []
    def fake(body):
        calls.append(body)
        if len(calls) == 1: return dict(stop_reason="tool_use", content=[dict(type="tool_use", id="t1", name="city_status", input=dict(city="vsk", scenario="crisis"))])
        assert body["messages"][-1]["content"][0]["type"] == "tool_result" and "days_to_failure" in body["messages"][-1]["content"][0]["content"]
        return dict(stop_reason="end_turn", content=[dict(type="text", text="Visakhapatnam has 35 days in a crisis (MODELED). Model trust is UNVALIDATED.")])
    monkeypatch.setattr(agent, "_post", fake); r = cl.post("/api/agent/ask", json={"question": "Crisis outlook for Vizag?", "city": "vsk"}).json()
    assert r["mode"] == "llm" and r["tool_calls"][0]["tool"] == "city_status" and "UNVALIDATED" in r["answer"] and calls[0]["tools"] and "ONLY numbers returned by your tools" in calls[0]["system"]
    monkeypatch.setattr(agent, "_post", lambda b: (_ for _ in ()).throw(OSError("down"))); r = cl.post("/api/agent/ask", json={"question": "Days in Guntur?"}).json()
    assert r["mode"] == "rules" and "unavailable" in r["warning"]
def test_agent_tools_reject_bad_arguments_and_cannot_write():
    with pytest.raises(ValueError): agent.run_tool("delete_everything", {}); 
    with pytest.raises(ValueError): agent.run_tool("city_status", {"city": "zzz"})
    assert agent.run_tool("city_status", {"city": "vsk", "scenario": "<script>", "evil": 1})["scenario"] == "now"
    assert all(n in ("city_status", "stretch_plan", "sensitivity", "deadlines", "state_stress", "ward_risk", "data_status", "model_trust", "decision_log") for n in agent.RUN)
def test_brief_has_all_sections():
    j = cl.get("/api/cities/vsk/brief").json(); md = j["markdown"]
    for h in ("Where we stand", "What to verify first", "Start-by dates", "If the monsoon fails", "Can we trust this?", "Decisions on record"): assert h in md
    assert "UNVALIDATED" in md and cl.get("/api/cities/zz/brief").status_code == 404 and cl.get("/api/cities/vsk/brief?scenario=zz").status_code == 422
def test_gate_and_alert_suffix():
    assert gate.city_trust("vsk") == "UNVALIDATED" and "not yet validated" in gate.alert_suffix("Visakhapatnam") and gate.status()["ml"]["ok"] is False
    from app import alerts; assert "not yet validated" in alerts.red_message(dict(city="Visakhapatnam", asof=None, reserve=10, day=5, deficit=100))
def test_assimilation_bias_needs_history_then_works():
    with LOCK: conn().execute("DELETE FROM reservoir_observations WHERE city_id='tpt'"); conn().commit()
    assert assim.bias("tpt", M.ACTIVE)["status"] == "NOT ENOUGH HISTORY"
    with LOCK:
        conn().execute("INSERT INTO reservoir_observations VALUES('tpt','ALL','2026-10-01',40.0,'x')"); conn().execute("INSERT INTO reservoir_observations VALUES('tpt','ALL','2026-10-31',30.0,'x')"); conn().commit()
    j = assim.bias("tpt", M.ACTIVE); assert j["status"] == "OK" and j["pairs"][0]["observed_drop_pts"] == 10.0 and j["median_model_to_observed_depletion"] > 0
    with LOCK: conn().execute("DELETE FROM reservoir_observations WHERE city_id='tpt' AND date IN ('2026-10-01','2026-10-31')"); conn().commit()
def test_decision_log_records_outcomes():
    i = cl.post("/api/cities/vsk/actions", json=dict(title="Start rainwater capture", owner="Works", lead_days=21, expected_gain_days=10)).json()["id"]
    assert cl.post(f"/api/actions/{i}/outcome", json=dict(note="Tanks filled, saved about 6 days", observed_gain_days=6)).status_code == 200 and cl.post("/api/actions/99999/outcome", json=dict(note="none here")).status_code == 404
    j = cl.get("/api/decision-log").json(); assert j["done"] >= 1 and j["with_outcome"] >= 1 and j["compared"] >= 1 and j["mean_observed_gain_days"] is not None
