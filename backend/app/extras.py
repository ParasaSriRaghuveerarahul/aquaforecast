"""v8.1 extras (features not found in the public AP water portals we reviewed):
1 Ward water security + tanker dispatch planner · 2 citizen reports with hotspot detection · 3 Water Security Index ranking
4 Action tracker with latest-start deadlines · 5 ward advisory text (English/Telugu draft).
Ward split is ILLUSTRATIVE until a utility supplies ward-wise data; everything is labelled so."""
import hashlib, math, os, time, datetime as dt
from fastapi import APIRouter, HTTPException, Request, Depends
from pydantic import BaseModel, Field
from . import notion_sync
from . import engine as E, auth, levels
from .db import conn, LOCK
router = APIRouter()
CITIES = {}                                    # set by main.py to the active cities
DEFAULT_NW = 12                                # used only for a city whose ward count has not been set in data/cities.json
def ward_count(c): return int(c.get("wards") or DEFAULT_NW)
KINDS = ("no_water", "low_pressure", "dirty_water", "leakage", "tanker_needed")
LEAD = {"Demand conservation drive": 7, "Industrial cut-back": 3, "Reservoir release": 3, "Rainwater capture": 21, "Recycling / reuse": 28, "New source / extraction": 42}
ILLUS = "ILLUSTRATIVE ward split (placeholder until the utility supplies ward-wise data); city figures are MODELED"
_hits = {}
def _init():
    with LOCK: conn().executescript("""CREATE TABLE IF NOT EXISTS citizen_reports(id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, city_id TEXT, ward INT, kind TEXT, note TEXT);
    CREATE TABLE IF NOT EXISTS action_items(id INTEGER PRIMARY KEY AUTOINCREMENT, city_id TEXT, created TEXT, title TEXT, owner TEXT, lead_days INT, status TEXT);""")
    for col in ("expected_gain_days INT", "outcome TEXT", "observed_gain_days INT", "closed TEXT"):
        try:
            with LOCK: conn().execute("ALTER TABLE action_items ADD COLUMN " + col); conn().commit()
        except Exception: pass
def _now(): return dt.datetime.now(dt.timezone.utc)
def purge_reports():
    """Data minimisation (DPDP): citizen reports are deleted after AQUA_REPORT_RETENTION_DAYS (default 30). Reports hold no names or phone numbers."""
    days = max(1, int(os.environ.get("AQUA_REPORT_RETENTION_DAYS", "30") or 30)); cut = (_now() - dt.timedelta(days=days)).isoformat()
    with LOCK: conn().execute("DELETE FROM citizen_reports WHERE ts<?", (cut,)); conn().commit()
def _city(cid):
    if cid not in CITIES: raise HTTPException(404, f"unknown city '{cid}'")
    return CITIES[cid]
def _h(s): return int(hashlib.sha256(s.encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
def _recent(cid, hours=48):
    _init(); since = (_now() - dt.timedelta(hours=hours)).isoformat()
    return [dict(r) for r in conn().execute("SELECT ward,kind,ts FROM citizen_reports WHERE city_id=? AND ts>=?", (cid, since)).fetchall()]
def wards(cid, scenario="now"):
    c = _city(cid); p = levels.params(E, c, scenario); s = E.simulate(c, p); h = E.horizon(c, p)
    NW = ward_count(c); raw = [0.5 + _h(f"{cid}:s:{i}") for i in range(NW)]; tot = sum(raw); rep = _recent(cid); out = []
    for i in range(NW):
        share = raw[i] / tot; tail = round(_h(f"{cid}:t:{i}"), 2); n = sum(1 for r in rep if r["ward"] == i + 1)
        base = h * (1 - .5 * tail); days = max(0, round(base - min(.3 * base, 3 * n)))
        out.append(dict(ward=i + 1, name=f"Ward {i + 1}", pop_share_pct=round(share * 100, 2 if NW > 30 else 1), demand_mld=round(c["D"] * share, 1), tail_end=tail,
                        reports_48h=n, safe_days=days, stress=E.status(days)))
    return c, p, s, h, out
@router.get("/api/cities/{cid}/wards")
def ward_view(cid: str, scenario: str = "now"):
    c, p, s, h, w = wards(cid, scenario)
    return dict(city=c["name"], city_safe_days=h, ward_count=len(w), ward_count_source="provided by the team (not independently verified)" if c.get("wards") else "placeholder: no ward count has been set for this city", wards=sorted(w, key=lambda x: x["safe_days"]), provenance=ILLUS, method="ward safe days = city days to failure, reduced for tail-end wards (far from source) and for recent citizen reports")
@router.get("/api/cities/{cid}/tankers")
def tankers(cid: str, fleet: int = 10, cap_kl: float = 10, trips: int = 3, ahead: int | None = None, scenario: str = "now"):
    if scenario not in E.SCEN: raise HTTPException(422, "unknown scenario")
    fleet, trips, cap_kl = max(0, min(fleet, 500)), max(1, min(trips, 8)), max(1, min(cap_kl, 30))
    c, p, s, h, w = wards(cid, scenario); a = max(0, min(ahead, E.TM)) if ahead is not None else (min(E.TM, h + 7) if h <= E.TM else E.TM)
    short = s["reserve_pct"][a] <= c["fl"] * 100 + 1e-9                 # tankers only matter once the reserve is at the failure floor
    gap = max(0, s["demand"][a] - s["supply"][a]) if short else 0       # MLD that the network cannot deliver on day `a`
    wt = [x["pop_share_pct"] * (.5 + x["tail_end"]) * (1 + .2 * x["reports_48h"]) for x in w]; tw = sum(wt) or 1
    need = [round(gap * 1000 * t / tw, 1) for t in wt]                  # kL/day (1 MLD = 1000 kL)
    cap = fleet * cap_kl * trips; left = cap; plan = []
    for x, n in sorted(zip(w, need), key=lambda z: -z[1]):
        give = min(n, left); left -= give
        plan.append(dict(ward=x["ward"], need_kl_day=n, assigned_kl_day=round(give, 1), tankers=math.ceil(give / (cap_kl * trips)) if give else 0, covered_pct=round(100 * give / n) if n else 100))
    total = sum(need)
    return dict(city=c["name"], scenario=scenario, day_used=a, shortfall_mld=round(gap, 1), capacity_kl_day=round(cap, 1), total_need_kl_day=round(total, 1), unserved_kl_day=round(max(0, total - cap), 1),
                tankers_needed_to_cover_all=math.ceil(total / (cap_kl * trips)) if total else 0, plan=plan, provenance=ILLUS,
                note=None if gap else f"No supply shortfall is projected on day {a} under this scenario, so no tankers are needed yet. Try a drought or crisis scenario.")
def wsi_row(cid, c):
    p = levels.params(E, c, "now"); s = E.simulate(c, p); h = E.horizon(c, p); st = c.get("status", {})
    runway = min(100, h / E.TM * 100); bal = min(100, s["supply"][0] / s["demand"][0] * 100); stor = max(0, min(100, (s["reserve_pct"][0] / 100 - c["fl"]) / (1 - c["fl"]) * 100))
    dq = 100 * sum(1 for k in ("storage", "demand", "supply") if str(st.get(k, "")).startswith("OFFICIAL")) / 3
    comp = dict(runway=round(runway), supply_demand=round(bal), storage_above_floor=round(stor), data_quality=round(dq)); wgt = dict(runway=.4, supply_demand=.25, storage_above_floor=.2, data_quality=.15)
    sc = round(sum(comp[k] * wgt[k] for k in comp)); return dict(city_id=cid, city=c["name"], score=sc, grade="A" if sc >= 80 else "B" if sc >= 65 else "C" if sc >= 50 else "D" if sc >= 35 else "E", days_to_failure=h, components=comp, stress=E.status(h))
@router.get("/api/wsi")
def wsi():
    rows = sorted((wsi_row(k, v) for k, v in CITIES.items()), key=lambda r: -r["score"])
    for i, r in enumerate(rows): r["rank"] = i + 1
    return dict(index="Water Security Index (0-100)", weights=dict(runway=.4, supply_demand=.25, storage_above_floor=.2, data_quality=.15), cities=rows,
                note="Transparent composite of modeled runway, supply/demand balance, storage above the failure floor and share of OFFICIAL inputs. Scores for cities with estimated inputs are indicative only.")
class Report(BaseModel):
    city: str; ward: int = Field(..., ge=1, le=1000); kind: str; note: str = Field("", max_length=200)
@router.post("/api/public/report")
def report(b: Report, request: Request):
    cc = _city(b.city)
    if b.ward > ward_count(cc): raise HTTPException(422, f"{cc['name']} has {ward_count(cc)} wards; ward must be 1-{ward_count(cc)}")
    if b.kind not in KINDS: raise HTTPException(422, f"kind must be one of {', '.join(KINDS)}")
    ip = hashlib.sha256(((request.client.host if request.client else "x") + "aqua").encode()).hexdigest()[:12]; now = time.time()
    _hits[ip] = [t for t in _hits.get(ip, []) if now - t < 3600]
    if len(_hits[ip]) >= 5: raise HTTPException(429, "Too many reports from this device; try again later")
    _hits[ip].append(now); _init(); note = "".join(ch for ch in b.note if ch.isprintable())[:200]        # no names or phone numbers are requested or stored
    purge_reports()
    with LOCK: conn().execute("INSERT INTO citizen_reports(ts,city_id,ward,kind,note) VALUES(?,?,?,?,?)", (_now().isoformat(timespec="seconds"), b.city, b.ward, b.kind, note))
    return dict(ok=True, message="Report received. Thank you.")
@router.get("/api/cities/{cid}/reports")
def reports(cid: str, who=Depends(auth.require("officer"))):
    _city(cid); rep = _recent(cid, 24); hot = {}
    for r in rep: hot[(r["ward"], r["kind"])] = hot.get((r["ward"], r["kind"]), 0) + 1
    return dict(last_24h=len(rep), hotspots=sorted([dict(ward=w, kind=k, count=n) for (w, k), n in hot.items() if n >= 3], key=lambda x: -x["count"]), rule="hotspot = 3 or more reports of the same kind from one ward in 24 hours; reports are unverified citizen input")
class Act(BaseModel):
    title: str = Field(..., min_length=3, max_length=120); owner: str = Field("", max_length=60); lead_days: int = Field(..., ge=0, le=120); expected_gain_days: int | None = Field(None, ge=0, le=365)
class Stat(BaseModel): status: str
@router.get("/api/action-catalog")
def catalog(): return dict(actions=[dict(title=k, lead_days=v) for k, v in LEAD.items()], note="Lead times are planning assumptions, not measurements")
@router.get("/api/cities/{cid}/actions")
def actions(cid: str, who=Depends(auth.require("officer"))):
    c = _city(cid); h = E.horizon(c, E.params(c, "now")); _init(); today = dt.date.today(); out = []
    for r in conn().execute("SELECT * FROM action_items WHERE city_id=? ORDER BY id", (cid,)).fetchall():
        r = dict(r); slack = h - r["lead_days"]; r.update(slack_days=slack, latest_start=(today + dt.timedelta(days=max(slack, -999))).isoformat(), late=(r["status"] != "done" and slack < 0 and r["status"] == "todo"))
        out.append(r)
    return dict(city=c["name"], days_to_failure=h, items=out, rule="latest start = today + (days to failure - lead time); an item still 'todo' past that point is LATE")
@router.post("/api/cities/{cid}/actions")
def add_action(cid: str, b: Act, request: Request, who=Depends(auth.require("officer"))):
    _city(cid); _init(); request.state.audit_detail = f"action added in {cid}: {b.title[:40]}"
    with LOCK: cur = conn().execute("INSERT INTO action_items(city_id,created,title,owner,lead_days,status,expected_gain_days) VALUES(?,?,?,?,?,'todo',?)", (cid, _now().isoformat(timespec="seconds"), b.title, b.owner, b.lead_days, b.expected_gain_days))
    notion_sync.record("Action created", "Task", status="Backlog", reference=f"action:{cur.lastrowid}",
                       summary=f"City: {cid}")
    return dict(ok=True, id=cur.lastrowid)
@router.post("/api/actions/{iid}/status")
def set_status(iid: int, b: Stat, request: Request, who=Depends(auth.require("officer"))):
    if b.status not in ("todo", "doing", "done"): raise HTTPException(422, "status must be todo, doing or done")
    _init(); request.state.audit_detail = f"action {iid} -> {b.status}"
    with LOCK: n = conn().execute("UPDATE action_items SET status=? WHERE id=?", (b.status, iid)).rowcount
    if not n: raise HTTPException(404, "no such action")
    statuses = {"todo": "Backlog", "doing": "In Progress", "done": "Done"}
    notion_sync.record("Action status changed", "Task", status=statuses[b.status], reference=f"action:{iid}")
    return dict(ok=True)
TE = {"NORMAL": "తాగునీటి సరఫరా సాధారణంగా ఉంది.", "WATCH": "నీటి నిల్వలపై నిఘా ఉంది. నీటిని పొదుపుగా వాడండి.",
      "HIGH RISK": "నీటి కొరత ప్రమాదం ఉంది. నీటిని పొదుపుగా వాడండి, అవసరమైన నీటిని నిల్వ చేసుకోండి.", "CRITICAL": "తీవ్రమైన నీటి కొరత ప్రమాదం. ట్యాంకర్ సమాచారం కోసం మునిసిపల్ కార్యాలయాన్ని సంప్రదించండి."}
EN = {"NORMAL": "Drinking-water supply is normal.", "WATCH": "Water stocks are being watched. Please use water carefully.", "HIGH RISK": "Risk of water shortage. Use water carefully and store what you need.", "CRITICAL": "Severe shortage risk. Contact the municipal office for tanker information."}
@router.get("/api/public/ward-advisory")
def advisory(city: str, ward: int):
    n = ward_count(_city(city))
    if not 1 <= ward <= n: raise HTTPException(422, f"ward must be 1-{n}")
    c, p, s, h, w = wards(city); x = w[ward - 1]
    return dict(city=c["name"], ward=x["name"], safe_days=x["safe_days"], level=x["stress"], english=f"{c['name']}, {x['name']}: {EN[x['stress']]} Estimated safe days: {x['safe_days']}.",
                telugu=f"{c['name']}, వార్డు {ward}: {TE[x['stress']]} అంచనా సురక్షిత రోజులు: {x['safe_days']}.", provenance=ILLUS, note="Telugu text is a draft and must be reviewed by a native speaker before public use")

class Outcome(BaseModel): note: str = Field(..., min_length=3, max_length=300); observed_gain_days: int | None = Field(None, ge=-365, le=365)
@router.post("/api/actions/{iid}/outcome")
def outcome(iid: int, b: Outcome, request: Request, who=Depends(auth.require("officer"))):
    _init(); request.state.audit_detail = f"action {iid} outcome recorded"
    with LOCK: n = conn().execute("UPDATE action_items SET outcome=?, observed_gain_days=?, closed=?, status='done' WHERE id=?", (b.note, b.observed_gain_days, _now().isoformat(timespec="seconds"), iid)).rowcount; conn().commit()
    if not n: raise HTTPException(404, "no such action")
    notion_sync.record("Action outcome recorded", "Task", status="Done", reference=f"action:{iid}")
    return dict(ok=True)
def decision_summary(cid=None):
    _init(); q = "SELECT status,expected_gain_days e,observed_gain_days o,outcome FROM action_items" + (" WHERE city_id=?" if cid else ""); rows = [dict(r) for r in conn().execute(q, (cid,) if cid else ()).fetchall()]
    both = [r for r in rows if r["e"] is not None and r["o"] is not None]
    return dict(total=len(rows), todo=sum(r["status"] == "todo" for r in rows), doing=sum(r["status"] == "doing" for r in rows), done=sum(r["status"] == "done" for r in rows), with_outcome=sum(bool(r["outcome"]) for r in rows),
                compared=len(both), mean_expected_gain_days=round(sum(r["e"] for r in both) / len(both), 1) if both else None, mean_observed_gain_days=round(sum(r["o"] for r in both) / len(both), 1) if both else None,
                note="Expected versus observed gain only counts actions where both were recorded. This log is how the model's advice gets checked against reality over time.")
@router.get("/api/decision-log")
def decision_log(who=Depends(auth.require("officer"))): return decision_summary()
