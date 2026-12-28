"""v8.2 Decision Lab: decision tools that public water portals (APWRIMS, RTGS AWARE, APSDMA, JJM dashboards) do not offer.
1 Stretch-to-date rationing planner · 2 Verify-first sensitivity · 3 State stress board · 4 Decision-deadline matrix · 5 Forecast receipts ledger.
All outputs are MODELED; ledger measures forecast STABILITY, not accuracy (accuracy needs real outcomes)."""
import hashlib, json, datetime as dt
from fastapi import APIRouter, HTTPException, Request, Depends
from . import engine as E, auth, levels
from .db import conn, LOCK
router = APIRouter(); CITIES = {}
LEAD = {"Demand conservation drive": 7, "Industrial cut-back": 3, "Reservoir release": 3, "Rainwater capture": 21, "Recycling / reuse": 28, "New source / extraction": 42}
def _c(cid):
    if cid not in CITIES: raise HTTPException(404, f"unknown city '{cid}'")
    return CITIES[cid]
def _sc(s):
    if s not in E.SCEN: raise HTTPException(422, "unknown scenario")
    return s
def _p(c, sc, rain=0., dem=0., cut=0.):
    p = levels.params(E, c, sc); p["rain"] += rain; p["dem"] = (1 + p["dem"] + dem) * (1 - cut) - 1; return p
def _h(c, **k): return E.horizon(c, _p(c, k.pop("sc", "now"), **k))
@router.get("/api/cities/{cid}/stretch")
def stretch(cid: str, target_days: int = 90, scenario: str = "now"):
    c = _c(cid); _sc(scenario); tgt = max(1, min(target_days, E.TM)); base = c["D"] * 1e6 / (c["pop_m"] * 1e6)
    curve = [dict(cut_pct=x, days=_h(c, sc=scenario, cut=x / 100)) for x in range(0, 65, 5)]
    hit = next((r for r in curve if r["days"] >= tgt), None)
    if hit:                                                             # refine to a 1% step
        hit = next(dict(cut_pct=x, days=_h(c, sc=scenario, cut=x / 100)) for x in range(max(0, hit["cut_pct"] - 5), hit["cut_pct"] + 1) if _h(c, sc=scenario, cut=x / 100) >= tgt)
    after = round(base * (1 - hit["cut_pct"] / 100)) if hit else None
    return dict(city=c["name"], scenario=scenario, target_days=tgt, days_without_cut=curve[0]["days"], achievable=bool(hit), min_uniform_cut_pct=hit["cut_pct"] if hit else None,
                gross_lpcd_before=round(base), gross_lpcd_after=after, benchmark_lpcd=dict(cpheeo_urban_with_sewerage=135, cpheeo_without_sewerage=70),
                below_basic_need=bool(after is not None and after < 70), curve=curve,
                note=None if hit else "Rationing alone (up to 60%) cannot reach this target; supply-side actions are also needed.",
                caveat="MODELED. Gross lpcd = total demand / population (includes non-domestic use); the cut is applied uniformly to demand.")
@router.get("/api/cities/{cid}/sensitivity")
def sensitivity(cid: str, scenario: str = "crisis"):
    c = _c(cid); _sc(scenario); st = c.get("status", {}); base = _h(c, sc=scenario); rows = []
    def run(f):
        r = []
        for m in (.9, 1.1): r.append(f(m))
        return r
    p0 = _p(c, scenario)                                               # starting stored VOLUME is held fixed while one input moves
    tests = [("Reservoir storage level", "storage", lambda m: E.horizon(c, {**p0, "r0": min(1, p0["r0"] * m)})),
             ("Demand growth rate", "demand", lambda m: E.horizon(c, {**p0, "gr": p0["gr"] * m})),
             ("Daily demand", "demand", lambda m: E.horizon({**c, "D": c["D"] * m}, p0)),
             ("Daily supply", "supply", lambda m: E.horizon({**c, "S": c["S"] * m}, p0)),
             ("Rainfall outlook (+/-10 pts)", "rain", lambda m: E.horizon(c, {**p0, "rain": p0["rain"] + (m - 1)}))]
    for name, key, f in tests:
        lo, hi = run(f); status = "MODELED" if key == "rain" else str(st.get(key, "ESTIMATED"))
        rows.append(dict(input=name, days_at_minus10=lo, days_at_plus10=hi, swing_days=abs(hi - lo), status=status, official=status.startswith("OFFICIAL")))
    rows.sort(key=lambda r: -r["swing_days"]); vf = next((r["input"] for r in rows if not r["official"] and r["swing_days"] > 0), None)
    return dict(city=c["name"], scenario=scenario, base_days=base, rows=rows, verify_first=vf, capped=base > E.TM,
                note="Verify first = the largest-swing input that is not yet OFFICIAL. " + ("Base case does not fail within the horizon, so swings are understated; use a drought or crisis scenario." if base > E.TM else ""))
@router.get("/api/stress")
def stress(rain: int = -30, demand: int = 10):
    rain, demand = max(-60, min(rain, 30)), max(-20, min(demand, 40)); rows = []
    for k, c in CITIES.items():
        p = _p(c, "now", rain / 100, demand / 100); s = E.simulate(c, p); h = E.horizon(c, p); a = min(60, E.TM)
        gap = max(0, s["demand"][a] - s["supply"][a]) if s["reserve_pct"][a] <= c["fl"] * 100 else 0
        rows.append(dict(city_id=k, city=c["name"], days_to_failure=h, status=E.status(h), shortfall_mld_day60=round(gap, 1)))
    rows.sort(key=lambda r: r["days_to_failure"])
    return dict(rain_shock_pct=rain, demand_shock_pct=demand, cities=rows, first_to_fail=rows[0]["city"] if rows[0]["days_to_failure"] <= E.TM else None, failing_within_60=sum(1 for r in rows if r["days_to_failure"] <= 60),
                statewide_shortfall_mld_day60=round(sum(r["shortfall_mld_day60"] for r in rows), 1), note="Combined shock applied to every city at once on top of the latest reported level. MODELED.")
@router.get("/api/deadlines")
def deadlines(scenario: str = "now"):
    _sc(scenario); today = dt.date.today(); rows = []
    for k, c in CITIES.items():
        h = _h(c, sc=scenario); rows.append(dict(city_id=k, city=c["name"], days_to_failure=h, actions=[dict(action=a, lead_days=l, slack_days=h - l, latest_start=(today + dt.timedelta(days=max(h - l, -999))).isoformat(), late=h - l < 0) for a, l in LEAD.items()]))
    rows.sort(key=lambda r: r["days_to_failure"])
    return dict(scenario=scenario, cities=rows, late_pairs=sum(1 for r in rows for a in r["actions"] if a["late"]), rule="latest start = today + days to failure - lead time; negative slack means the action can no longer finish in time", note="Lead times are planning assumptions, not measurements")
def _init():
    with LOCK: conn().executescript("CREATE TABLE IF NOT EXISTS forecast_ledger(id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, payload TEXT, prev TEXT, hash TEXT);")
def _hash(prev, payload): return hashlib.sha256((prev + payload).encode()).hexdigest()
def _verify(rows):
    prev = "0" * 64
    for r in rows:
        if r["prev"] != prev or _hash(prev, r["payload"]) != r["hash"]: return False, r["id"]
        prev = r["hash"]
    return True, None
@router.post("/api/ledger/snapshot")
def snapshot(request: Request, who=Depends(auth.require("officer"))):
    _init(); now = dt.datetime.now(dt.timezone.utc); today = now.date()
    payload = json.dumps({k: dict(days=(h := _h(c)), predicted_failure_date=(today + dt.timedelta(days=h)).isoformat() if h <= E.TM else None) for k, c in CITIES.items()}, sort_keys=True)
    with LOCK:
        last = conn().execute("SELECT hash FROM forecast_ledger ORDER BY id DESC LIMIT 1").fetchone(); prev = last["hash"] if last else "0" * 64
        cur = conn().execute("INSERT INTO forecast_ledger(ts,payload,prev,hash) VALUES(?,?,?,?)", (now.isoformat(timespec="seconds"), payload, prev, _hash(prev, payload)))
    request.state.audit_detail = f"forecast snapshot #{cur.lastrowid}"; return dict(ok=True, id=cur.lastrowid)
@router.get("/api/ledger")
def ledger():
    _init(); rows = [dict(r) for r in conn().execute("SELECT * FROM forecast_ledger ORDER BY id").fetchall()]; ok, bad = _verify(rows); today = dt.date.today(); drift = {}
    for r in rows:
        age = (today - dt.datetime.fromisoformat(r["ts"]).date()).days
        if age < 7: continue
        for k, v in json.loads(r["payload"]).items():
            if v["predicted_failure_date"] and k in CITIES:
                new = _h(CITIES[k]); 
                if new <= E.TM: drift.setdefault(k, []).append(abs((today + dt.timedelta(days=new) - dt.date.fromisoformat(v["predicted_failure_date"])).days))
    score = [dict(city_id=k, snapshots=len(v), mean_abs_drift_days=round(sum(v) / len(v), 1)) for k, v in drift.items()]
    return dict(entries=len(rows), chain_valid=ok, first_bad_entry=bad, latest=[dict(id=r["id"], ts=r["ts"], hash=r["hash"][:16]) for r in rows[-10:]][::-1], stability=score,
                note="Every warning is time-stamped in a hash-chained ledger so changes cannot be hidden. Stability = how far the predicted failure date has moved since a snapshot at least 7 days old. This is NOT accuracy; accuracy needs real outcomes.")
