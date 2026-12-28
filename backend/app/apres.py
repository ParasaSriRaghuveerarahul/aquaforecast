"""Andhra Pradesh reservoir levels (latest daily observations).
Source: APWRIMS (Govt. of Andhra Pradesh) daily readings, read from the per-reservoir pages of ap-reservoirs.vercel.app (a THIRD-PARTY site that republishes APWRIMS;
change `base` in data/ap_reservoirs.json if an official endpoint is obtained). A city's level = sum(storage)/sum(capacity) over its listed reservoirs, written to
reservoir_observations so the engine, alerts and screens use the same number. A city is updated only when ALL its reservoirs were read and passed the checks: no partial composites.
A bundled snapshot (data/ap_reservoirs_snapshot.json, 28 Nov 2026) is loaded once so the app starts with real, dated levels; a live sync overwrites it."""
import html, json, os, pathlib, re, time, urllib.request, datetime as dt
from fastapi import APIRouter, Depends
from . import auth
from .db import conn, LOCK
router = APIRouter()
DATA = pathlib.Path(__file__).parents[2] / "data"
DS = "AP reservoir levels (APWRIMS daily)"
_UA = "AquaForecast/9 (public-data reader; non-commercial)"
def _cfg(): return json.loads((DATA / "ap_reservoirs.json").read_text())
def _now(): return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
def _init():
    conn().executescript("""CREATE TABLE IF NOT EXISTS ap_reservoirs(date TEXT,city_id TEXT,slug TEXT,name TEXT,cap_tmc REAL,stor_tmc REAL,pct REAL,src TEXT,fetched_at TEXT,PRIMARY KEY(date,city_id,slug));""")
def text_of(raw):
    t = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", raw); t = re.sub(r"(?s)<[^>]+>", " ", t)
    return re.sub(r"\s+", " ", html.unescape(t)).strip()
def parse_page(raw):
    """Returns (date, cap_tmc, stor_tmc, pct) from one reservoir page, or raises ValueError (loud, never a guess)."""
    t = text_of(raw); cap = re.search(r"Capacity ([\d,.]+) ?TMC", t)
    m = re.search(r"Latest .{0,90}? Information (\d{1,2} [A-Za-z]{3} \d{4}) Storage ([\d,.]+) ?TMC Storage % ([\d.]+) ?%", t)
    if not (cap and m): raise ValueError("could not read capacity / latest observation; the page layout may have changed")
    c, s, p = float(cap.group(1).replace(",", "")), float(m.group(2).replace(",", "")), float(m.group(3))
    d = dt.datetime.strptime(m.group(1), "%d %b %Y").date()
    if c <= 0 or s < 0 or s > c * 1.02: raise ValueError(f"implausible reading: {s} of {c} TMC")
    if abs(s / c * 100 - p) > 1.5: raise ValueError(f"storage % ({p}) does not match storage/capacity ({s / c * 100:.1f})")
    if d > dt.date.today() + dt.timedelta(days=1): raise ValueError(f"observation date {d} is in the future")
    return d.isoformat(), c, s, p
def _fetch(slug):
    time.sleep(0.4)
    return urllib.request.urlopen(urllib.request.Request(_cfg()["base"] + slug, headers={"User-Agent": _UA}), timeout=20).read().decode("utf-8", "replace")
def _store(db, city, rows, src, ts):
    """rows: [(date, slug, name, cap, stor)] for ONE city -> ap_reservoirs + one composite observation (date = the OLDEST reading)."""
    cap, stor = sum(r[3] for r in rows), sum(r[4] for r in rows); d = min(r[0] for r in rows)
    for dd, slug, name, c, s in rows: db.execute("INSERT OR REPLACE INTO ap_reservoirs VALUES(?,?,?,?,?,?,?,?,?)", (dd, city, slug, name, c, s, round(s / c * 100, 1), src, ts))
    db.execute("INSERT OR REPLACE INTO reservoir_observations VALUES(?,?,?,?,?)", (city, "ALL", d, round(stor / cap * 100, 2), ts))
def seed():
    """Loads the bundled dated snapshot once (idempotent). Never overwrites a newer live reading."""
    snap = json.loads((DATA / "ap_reservoirs_snapshot.json").read_text()); ts = _now()
    with LOCK:
        _init(); db = conn(); by = {}
        for r in snap["reservoirs"]: by.setdefault(r["city"], []).append((r["date"], r["slug"], r["name"], r["cap_tmc"], r["stor_tmc"]))
        for city, rows in by.items():
            if db.execute("SELECT 1 FROM reservoir_observations WHERE city_id=? AND date>=?", (city, min(r[0] for r in rows))).fetchone(): continue
            _store(db, city, rows, "snapshot", ts)
        db.commit()
def check(cities=None, force=False):
    """Reads every configured reservoir page. Safe to call every poll cycle (re-reads at most every AP_RES_CHECK_HOURS, default 3)."""
    hours = float(os.environ.get("AP_RES_CHECK_HOURS") or 3); cfg = _cfg()["cities"]
    with LOCK:
        _init(); last = conn().execute("SELECT MAX(ts) FROM data_ingestion_logs WHERE dataset=?", (DS,)).fetchone()[0]
    if last and not force and (dt.datetime.now(dt.timezone.utc) - dt.datetime.fromisoformat(last)).total_seconds() < hours * 3600: return "SKIPPED"
    ts = _now(); got, results = {}, {}
    for city, lst in cfg.items():
        if cities is not None and city not in cities: continue
        rows, err = [], None
        for slug, name in lst:
            if slug not in got:
                try: got[slug] = parse_page(_fetch(slug))
                except Exception as e: got[slug] = e
            g = got[slug]
            if isinstance(g, Exception): err = f"{name}: {g}"; break
            rows.append((g[0], slug, name, g[1], g[2]))
        results[city] = (rows, err)
    with LOCK:
        db = conn(); ok = 0
        for city, (rows, err) in results.items():
            if not err and rows: _store(db, city, rows, "live", ts); ok += 1
            db.execute("INSERT INTO data_ingestion_logs(source,dataset,city_id,ts,records_received,records_valid,records_rejected,ok,error) VALUES(?,?,?,?,?,?,?,?,?)",
                       ("APWRIMS via ap-reservoirs.vercel.app", DS, city, ts, len(cfg[city]), len(rows) if not err else 0, 0 if not err else 1, 0 if err else 1, err))
        db.commit()
    return "UPDATED" if ok else "FAILED"
def status():
    with LOCK:
        _init(); db = conn(); out = []; names = {c: {s: n for s, n in v} for c, v in _cfg()["cities"].items()}
        for city in names:
            d = db.execute("SELECT MAX(date) FROM ap_reservoirs WHERE city_id=?", (city,)).fetchone()[0]
            if not d: continue
            rows = [dict(r) for r in db.execute("SELECT slug,name,cap_tmc,stor_tmc,pct,src,date FROM ap_reservoirs WHERE city_id=? AND date=?", (city, d)).fetchall()]
            cap, stor = sum(r["cap_tmc"] for r in rows), sum(r["stor_tmc"] for r in rows)
            out.append(dict(city_id=city, level_pct=round(stor / cap * 100, 1), as_of=min(r["date"] for r in rows), source=rows[0]["src"], reservoirs=rows))
        last = db.execute("SELECT MAX(ts) FROM data_ingestion_logs WHERE dataset=? AND ok=1", (DS,)).fetchone()[0]
    snap = json.loads((DATA / "ap_reservoirs_snapshot.json").read_text())
    return dict(dataset=DS, last_live_success=last, cities=out, context=snap["context"], snapshot_source=snap["source"],
                note="Levels come from APWRIMS daily readings republished by a third-party site; 'snapshot' rows are the bundled 28 Nov 2026 reading until a live sync succeeds. Cities not listed keep an estimated pool.")
@router.get("/api/ap-reservoirs")
def ap_reservoirs(): return status()
@router.post("/api/ap-reservoirs/check")
def ap_check(who=Depends(auth.require("officer"))): r = check(force=True); return dict(result=r, **status())
