import os; os.environ.setdefault("AQUA_DB", ":memory:"); os.environ["AQUA_POLL"] = "0"
import datetime as dt, pytest
from fastapi.testclient import TestClient
import app.main as M
from app import apres
from app.db import conn, LOCK
cl = TestClient(M.app)
def page(name, d, cap, stor, pct):
    return f"<html><head><style>x{{}}</style><script>var a='Storage 1 TMC'</script></head><body><h1>{name} Reservoir</h1><p>Data available</p><div>Capacity</div><div>{cap:.2f} TMC</div><div>FRL</div><div>373.77 ft</div><h2>Latest {name} Reservoir Information</h2><p>{d}</p><div>Storage</div><div>{stor:.2f} TMC</div><div>Storage %</div><div>{pct}%</div><div>Inflow</div></body></html>"
@pytest.fixture
def clean():
    yield
    with LOCK:
        conn().execute("DELETE FROM reservoir_observations WHERE city_id IN ('vsk','nlr','vjw','tpt','atp') AND date>='2026-11-29'"); conn().execute("DELETE FROM ap_reservoirs WHERE date>='2026-11-29'")
        conn().execute("DELETE FROM data_ingestion_logs WHERE dataset=?", (apres.DS,)); conn().commit()
def test_parse_page_ok_and_loud_failures():
    assert apres.parse_page(page("RAIWADA RESERVOIR", "28 Nov 2026", 3.60, 3.27, 90.8)) == ("2026-11-28", 3.60, 3.27, 90.8)
    for bad in ("<html>nothing here</html>", page("X", "28 Nov 2026", 3.60, 3.27, 70.0), page("X", "28 Nov 2026", 3.60, 9.0, 250.0), page("X", "01 Jan 2099", 3.60, 3.27, 90.8)):
        with pytest.raises(ValueError): apres.parse_page(bad)
def test_seed_is_idempotent_and_serves_dated_levels():
    apres.seed(); apres.seed(); j = cl.get("/api/ap-reservoirs").json(); v = next(c for c in j["cities"] if c["city_id"] == "vsk")
    assert v["level_pct"] == 93.7 and v["as_of"] == "2026-11-28" and len(v["reservoirs"]) == 3 and j["context"]["india_178"]["pct"] == 60.19
    assert cl.get("/api/cities/vsk/levels/latest").json()["storage_pct"] == pytest.approx(93.7, abs=0.1)
def test_live_check_writes_composite_and_never_partial(monkeypatch, clean):
    d = (dt.date.today() + dt.timedelta(days=0)).strftime("%d %b %Y")
    pages = {"raiwada-reservoir": page("RAIWADA", d, 3.60, 1.80, 50.0), "thatipudi-reservoir": page("THATIPUDI", d, 3.33, 1.665, 50.0), "mehadrigadd-reservoir": page("MEHADRIGADD", d, 1.17, 0.585, 50.0),
             "somasila-reservoir": "<html>broken layout</html>"}
    monkeypatch.setattr(apres, "_fetch", lambda slug: pages[slug] if slug in pages else (_ for _ in ()).throw(OSError("offline")))
    with LOCK: conn().execute("DELETE FROM reservoir_observations WHERE date>='2026-11-29'"); conn().commit()
    if dt.date.today().isoformat() <= "2026-11-28": pytest.skip("clock is before the snapshot date")
    assert apres.check(force=True) == "UPDATED"
    r = conn().execute("SELECT storage_pct,date FROM reservoir_observations WHERE city_id='vsk' ORDER BY date DESC LIMIT 1").fetchone(); assert r["storage_pct"] == 50.0
    assert conn().execute("SELECT COUNT(*) FROM reservoir_observations WHERE city_id='nlr' AND date>='2026-11-29'").fetchone()[0] == 0     # broken page: nothing written for that city
    logs = {x["city_id"]: x["ok"] for x in conn().execute("SELECT city_id,ok FROM data_ingestion_logs WHERE dataset=?", (apres.DS,)).fetchall()}; assert logs["vsk"] == 1 and logs["nlr"] == 0 and logs["vjw"] == 0
    assert apres.check() == "SKIPPED"
    assert any(x["dataset"] == apres.DS for x in cl.get("/api/data-health").json()["datasets"])
