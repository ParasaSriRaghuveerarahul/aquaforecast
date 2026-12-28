import os; os.environ.setdefault("AQUA_DB", ":memory:"); os.environ["AQUA_POLL"] = "0"
from fastapi.testclient import TestClient
import app.main as M
from app import extras as X
cl = TestClient(M.app)
def test_wards_and_tankers():
    j = cl.get("/api/cities/vsk/wards").json(); assert len(j["wards"]) == 120 and "ILLUSTRATIVE" in j["provenance"]
    assert abs(sum(w["pop_share_pct"] for w in j["wards"]) - 100) < 1 and j["wards"] == sorted(j["wards"], key=lambda w: w["safe_days"])
    assert j == cl.get("/api/cities/vsk/wards").json()                                  # deterministic
    t = cl.get("/api/cities/vsk/tankers?fleet=2&cap_kl=10&trips=2&scenario=crisis").json()
    assert t["capacity_kl_day"] == 40 and t["total_need_kl_day"] > 0 and t["unserved_kl_day"] > 0 and all(p["assigned_kl_day"] <= p["need_kl_day"] + .1 for p in t["plan"])
    assert cl.get("/api/cities/vsk/tankers").json()["total_need_kl_day"] == 0 and cl.get("/api/cities/vsk/tankers?scenario=x").status_code == 422
    assert sum(p["assigned_kl_day"] for p in t["plan"]) <= 40.1 and cl.get("/api/cities/zzz/wards").status_code == 404
def test_wsi():
    r = cl.get("/api/wsi").json()["cities"]; assert [x["rank"] for x in r] == list(range(1, len(r) + 1)) and all(0 <= x["score"] <= 100 for x in r)
    assert r == sorted(r, key=lambda x: -x["score"])
def test_reports_hotspot_and_limits():
    X._hits.clear()
    for _ in range(3): assert cl.post("/api/public/report", json=dict(city="kak", ward=4, kind="no_water", note="dry")).status_code == 200
    assert cl.post("/api/public/report", json=dict(city="kak", ward=4, kind="bogus")).status_code == 422
    assert cl.post("/api/public/report", json=dict(city="kak", ward=99, kind="leakage")).status_code == 422
    h = cl.get("/api/cities/kak/reports").json(); assert any(x["ward"] == 4 and x["count"] >= 3 for x in h["hotspots"])
    assert next(w for w in cl.get("/api/cities/kak/wards").json()["wards"] if w["ward"] == 4)["reports_48h"] >= 3
    X._hits.clear()
    codes = [cl.post("/api/public/report", json=dict(city="kak", ward=1, kind="leakage")).status_code for _ in range(7)]; assert codes.count(429) == 2
def test_actions_and_advisory():
    i = cl.post("/api/cities/vsk/actions", json=dict(title="Start rainwater capture", owner="Water Works", lead_days=21)).json()["id"]
    a = cl.get("/api/cities/vsk/actions").json(); it = next(x for x in a["items"] if x["id"] == i); assert it["slack_days"] == a["days_to_failure"] - 21
    assert cl.post(f"/api/actions/{i}/status", json=dict(status="done")).status_code == 200 and cl.post(f"/api/actions/{i}/status", json=dict(status="x")).status_code == 422
    assert cl.post("/api/actions/9999/status", json=dict(status="done")).status_code == 404
    v = cl.get("/api/public/ward-advisory?city=vsk&ward=3").json(); assert "Ward 3" in v["english"] and "వార్డు 3" in v["telugu"]
    assert len(cl.get("/api/action-catalog").json()["actions"]) == 6

def test_report_retention_purge(monkeypatch):
    from app.db import conn, LOCK
    X._init(); old = (X._now() - X.dt.timedelta(days=45)).isoformat()
    with LOCK: conn().execute("INSERT INTO citizen_reports(ts,city_id,ward,kind,note) VALUES(?,?,?,?,?)", (old, "kak", 2, "leakage", "old")); conn().commit()
    X.purge_reports(); assert conn().execute("SELECT COUNT(*) FROM citizen_reports WHERE note='old'").fetchone()[0] == 0

COUNTS = dict(vsk=120, kak=50, vjw=86, rjy=72, amr=16, gnt=76, nlr=72)
def test_ward_counts_follow_the_numbers_given_by_the_team():
    for k, n in COUNTS.items():
        j = cl.get(f"/api/cities/{k}/wards").json(); assert len(j["wards"]) == j["ward_count"] == n and "provided by the team" in j["ward_count_source"], k
        assert abs(sum(w["pop_share_pct"] for w in j["wards"]) - 100) < 1.5 and sorted(w["ward"] for w in j["wards"]) == list(range(1, n + 1))
        t = cl.get(f"/api/cities/{k}/tankers?scenario=crisis").json(); assert len(t["plan"]) == n
    for k in ("tpt", "atp"):
        j = cl.get(f"/api/cities/{k}/wards").json(); assert j["ward_count"] == 12 and "placeholder" in j["ward_count_source"]            # no number was given for these two
def test_ward_numbers_are_checked_against_each_citys_own_count():
    X._hits.clear(); ok = dict(city="kak", kind="leakage", note="x")
    assert cl.post("/api/public/report", json={**ok, "ward": 50}).status_code == 200
    r = cl.post("/api/public/report", json={**ok, "ward": 51}); assert r.status_code == 422 and "Kakinada has 50 wards" in r.json()["detail"]
    assert cl.post("/api/public/report", json={**ok, "ward": 0}).status_code == 422 and cl.post("/api/public/report", json={**ok, "city": "amr", "ward": 17}).status_code == 422 and cl.post("/api/public/report", json={**ok, "city": "amr", "ward": 16}).status_code == 200
    assert cl.get("/api/public/ward-advisory?city=vsk&ward=120").status_code == 200 and cl.get("/api/public/ward-advisory?city=vsk&ward=121").status_code == 422
    assert cl.get("/api/public/ward-advisory?city=tpt&ward=12").status_code == 200 and cl.get("/api/public/ward-advisory?city=tpt&ward=13").status_code == 422 and cl.get("/api/public/ward-advisory?city=zz&ward=1").status_code == 404
    X._hits.clear()
def test_a_ward_report_lowers_that_wards_safe_days_in_a_big_city():
    X._hits.clear(); before = next(w for w in cl.get("/api/cities/vsk/wards?scenario=crisis").json()["wards"] if w["ward"] == 87)["safe_days"]
    for _ in range(4): cl.post("/api/public/report", json=dict(city="vsk", ward=87, kind="no_water", note="dry"))
    after = next(w for w in cl.get("/api/cities/vsk/wards?scenario=crisis").json()["wards"] if w["ward"] == 87); assert after["reports_48h"] >= 4 and after["safe_days"] < before; X._hits.clear()
