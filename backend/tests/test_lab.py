import os; os.environ.setdefault("AQUA_DB", ":memory:"); os.environ["AQUA_POLL"] = "0"
from fastapi.testclient import TestClient
import app.main as M
cl = TestClient(M.app)
def test_stretch():
    j = cl.get("/api/cities/vsk/stretch?target_days=100&scenario=crisis").json(); assert j["days_without_cut"] < 100 and j["achievable"] and 0 < j["min_uniform_cut_pct"] <= 60
    assert j["curve"][0]["days"] <= j["curve"][-1]["days"] and j["gross_lpcd_after"] < j["gross_lpcd_before"]
    assert cl.get("/api/cities/vsk/stretch?scenario=zz").status_code == 422 and cl.get("/api/cities/zz/stretch").status_code == 404
    assert cl.get("/api/cities/vsk/stretch?target_days=1").json()["min_uniform_cut_pct"] == 0
def test_sensitivity():
    j = cl.get("/api/cities/vsk/sensitivity").json(); r = j["rows"]; assert [x["swing_days"] for x in r] == sorted((x["swing_days"] for x in r), reverse=True) and len(r) == 5 and j["verify_first"]
def test_stress_and_deadlines():
    a = cl.get("/api/stress?rain=-10&demand=0").json(); b = cl.get("/api/stress?rain=-50&demand=30").json()
    assert b["failing_within_60"] >= a["failing_within_60"] and b["statewide_shortfall_mld_day60"] >= a["statewide_shortfall_mld_day60"] and a["cities"] == sorted(a["cities"], key=lambda r: r["days_to_failure"])
    d = cl.get("/api/deadlines?scenario=crisis").json(); assert d["late_pairs"] > 0 and all(len(c["actions"]) == 6 for c in d["cities"])
def test_ledger_chain():
    for _ in range(2): assert cl.post("/api/ledger/snapshot").status_code == 200
    j = cl.get("/api/ledger").json(); assert j["entries"] >= 2 and j["chain_valid"]
    from app.db import conn, LOCK
    with LOCK: conn().execute("UPDATE forecast_ledger SET payload=? WHERE id=1", ("{}",))
    assert cl.get("/api/ledger").json()["chain_valid"] is False
