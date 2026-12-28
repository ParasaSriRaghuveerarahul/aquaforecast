"""Water Watch agent: an agentic loop that creates its own tasks and, within limits set by an administrator, executes them.
OBSERVE every city -> INVESTIGATE (read-only tools) -> DECIDE (fixed rules, never the language model) -> create TASKS (proposals) -> EXECUTE the ones the autonomy policy allows -> VERIFY the effect ->
hand the rest to a human -> later CHECK the prediction against reality -> STAND DOWN when the city recovers.
Autonomy is a setting, not a surprise: SUPERVISED (everything waits for a person), ASSISTED (internal work runs by itself: action tracker, staff alert, data refresh, brief, stand-down; public advisories wait),
AUTONOMOUS (everything runs by itself, but a public advisory is still held unless the reading is fresh and official and the model is validated, or an admin knowingly allows it).
Always: a fixed allow-list of six actions, a kill switch, a daily cap, verification of every result, an Undo where one is possible, a full trace and an audit trail. An AI model (optional) only writes the analyst note."""
import json, os, re, threading, time, uuid, datetime as dt
from fastapi import APIRouter, HTTPException, Request, Depends
from pydantic import BaseModel, Field
from . import engine as E, agent, alerts, extras, gate, auth, apres, notion_sync
from .db import conn, LOCK
router = APIRouter(); CITIES = {}; _RUN = threading.Lock()
RANK = {"NORMAL": 0, "WATCH": 1, "HIGH RISK": 2, "CRITICAL": 3}
def _now(): return dt.datetime.now(dt.timezone.utc)
def uuid_hex(): return uuid.uuid4().hex[:12]
def _iso(t=None): return (t or _now()).isoformat(timespec="seconds")
def _state(k, d=None):
    r = conn().execute("SELECT value FROM agent_state WHERE key=?", (k,)).fetchone(); return r["value"] if r else d
def _set(k, v):
    with LOCK: conn().execute("INSERT OR REPLACE INTO agent_state VALUES(?,?)", (k, str(v))); conn().commit()
def enabled(): return _state("enabled", "1") == "1"
def mode(): return "llm" if os.environ.get("ANTHROPIC_API_KEY") else "rules"
LEVELS = ("supervised", "assisted", "autonomous")
AUTO_KINDS = dict(supervised=(), assisted=("action", "data", "brief", "escalation", "standdown"), autonomous=("advisory", "action", "data", "brief", "escalation", "standdown"))
NETWORK_KINDS = ("data",)                      # these may take seconds (they read the internet), so they run outside the database lock
def autonomy():
    v = _state("autonomy") or os.environ.get("AQUA_AGENT_AUTONOMY", "assisted"); return v if v in LEVELS else "assisted"
def allow_unvalidated(): return _state("allow_unvalidated_public", "0") == "1"
def policy(): a = autonomy(); return {k: ("auto" if k in AUTO_KINDS[a] else "approve") for k in sorted(EXEC)}
def _env_int(k, d):
    try: return max(0, int(os.environ.get(k, d)))
    except ValueError: return d
# ------------------------------------------------------------ one run
def _last_obs(cid):
    r = conn().execute("SELECT date,storage_pct,uploaded_at FROM reservoir_observations WHERE city_id=? ORDER BY date DESC LIMIT 1", (cid,)).fetchone(); return dict(r) if r else None
def _dup(cid, dedupe, hours):
    since = _iso(_now() - dt.timedelta(hours=hours))
    return conn().execute("SELECT 1 FROM agent_proposals WHERE city_id=? AND dedupe=? AND (status='pending' OR (status IN ('executed','rejected') AND ts>?))", (cid, dedupe, since)).fetchone() is not None
def _has_open(cid):
    c = conn(); return bool(c.execute("SELECT 1 FROM public_notices WHERE city_id=? AND expires>?", (cid, _iso())).fetchone() or c.execute("SELECT 1 FROM agent_proposals WHERE city_id=? AND status='pending' AND kind!='standdown'", (cid,)).fetchone())
def run_once(trigger="manual"):
    if not enabled(): raise PermissionError("the agent is switched off (kill switch)")
    if not _RUN.acquire(blocking=False): raise RuntimeError("a run is already in progress")
    t0 = time.perf_counter(); started = notion_sync.now()
    try:
        trace, findings, props = [], [], []; ts = _iso()
        def T(step, city, detail, **kw): trace.append(dict(step=step, city=city, detail=detail, **kw))
        def tool(name, city, **args):
            r = agent.run_tool(name, dict(city=city, **args)); T("investigate", city, f"{name}({', '.join(f'{k}={v}' for k, v in args.items())})", tool=name, result=_short(r)); return r
        with LOCK: expired = _expire()
        T("plan", None, f"autonomy level: {autonomy()} (policy: " + ", ".join(f"{k}={v}" for k, v in policy().items()) + ")")
        if expired: T("housekeeping", None, f"{expired} proposal(s) expired without a decision")
        for cid, c in CITIES.items():
            s = agent.run_tool("city_status", dict(city=cid, scenario="now")); lvl = s["alert_level"]; days = s["days_to_failure"]; num = 999 if "more" in str(days) else int(days); nm = c["name"]
            T("observe", cid, f"{nm}: {days} days, {lvl}, reservoir {s['level_now_pct']}% ({s['level_source']})", tool="city_status", result=_short(s))
            prev = json.loads(_state("snap:" + cid, "null") or "null"); ch = []
            if prev:
                if s["level_now_pct"] is not None and prev.get("level") is not None and prev["level"] - s["level_now_pct"] >= 3: ch.append(f"reservoir fell {prev['level'] - s['level_now_pct']:.1f} points since the last run")
                if RANK[lvl] > RANK[prev["alert"]]: ch.append(f"alert level rose from {prev['alert']} to {lvl}")
            _set("snap:" + cid, json.dumps(dict(level=s["level_now_pct"], alert=lvl, days=num, ts=ts)))
            f = dict(city=nm, city_id=cid, alert=lvl, days=str(days), level=s["level_now_pct"], changes=ch, proposed=[]); findings.append(f)
            def add(kind, sev, title, en, te, payload, hours=48, _cid=cid, _f=f):
                key = f"{kind}:{title}"
                if _dup(_cid, key, hours): T("decide", _cid, f"skip duplicate {kind}: {title}"); return
                props.append(dict(city_id=_cid, kind=kind, severity=sev, title=title, body_en=en, body_te=te, payload=payload, dedupe=key)); _f["proposed"].append(title); T("decide", _cid, f"create task: {kind} ({sev}): {title}")
            if lvl == "NORMAL" and not ch:
                T("decide", cid, "NORMAL and unchanged: nothing new to do")
                if _has_open(cid): add("standdown", "WATCH", f"Stand down: {nm} is back to NORMAL", f"{nm} is NORMAL again ({days} days). Withdraw the public notice and clear the waiting tasks for this city.", "", dict(city_id=cid), hours=24)
                continue
            trust = tool("model_trust", cid)["trust"]; sens = tool("sensitivity", cid, scenario="crisis"); dl = tool("deadlines", cid, scenario="now")["cities"][0]; ob = _last_obs(cid)
            soon = [(a, d) for a, d in dl["latest_start"].items() if (dt.date.fromisoformat(d) - dt.date.today()).days <= 7]
            caveat = " (indicative: the model is not yet validated)" if trust != "VALIDATED" else ""; verify = sens["verify_first"] or "no unverified input"; late = dl["late"]
            if RANK[lvl] >= 1:
                add("advisory", lvl, f"Public advisory: {nm} ({lvl})", f"{nm}: {extras.EN[lvl]} Estimated days to shortage: {days}{caveat}.", f"{nm}: {extras.TE[lvl]} అంచనా రోజులు: {days}.", dict(city_id=cid, level=lvl, te_reviewed=False))
            if RANK[lvl] >= 2:
                add("escalation", lvl, f"Alert staff: {nm} is {lvl}", f"[AQUAFORECAST] {lvl} for {nm}: {days} days to failure{caveat}." + (f" Remedies already late: {', '.join(late)}." if late else "") + f" Verify first: {verify}. Review in the Water Watch tab.", "", dict(city_id=cid, level=lvl), hours=12)
            for a, d in soon:
                add("action", lvl, f"Start {a} in {nm} by {d}", f"{a} must start by {d} or it cannot finish before the projected shortage{caveat}.", "", dict(city_id=cid, remedy=a, latest_start=d, lead_days=dict(extras.LEAD).get(a, 0)), hours=168)
            stale = ob and (dt.date.today() - dt.date.fromisoformat(ob["date"])).days > _env_int("AQUA_AGENT_STALE_DAYS", 10)
            fails = conn().execute("SELECT COUNT(*) FROM agent_proposals WHERE kind='data' AND city_id=? AND status='failed' AND ts>?", (cid, _iso(_now() - dt.timedelta(hours=24)))).fetchone()[0]
            if stale and fails >= 3: T("decide", cid, f"data refresh failed {fails} times in 24 h: not retrying for now (check Data & Sources)")
            elif stale:
                add("data", "WATCH", f"Refresh the reservoir reading for {nm} (last: {ob['date']})", f"The latest reservoir reading for {nm} is from {ob['date']}. The agent will re-read the reservoir sources and report what it finds.", "", dict(city_id=cid, last=ob["date"]), hours=72)
            if RANK[lvl] >= 1 and not conn().execute("SELECT 1 FROM agent_proposals WHERE city_id=? AND kind='brief' AND ts>?", (cid, _iso(_now() - dt.timedelta(days=7)))).fetchone():
                md = agent.brief(cid, "now", who=None)["markdown"]; add("brief", lvl, f"Weekly brief: {nm}", md, "", dict(city_id=cid), hours=168)
            prediction(cid, s)
        props.sort(key=lambda p: -RANK.get(p["severity"], 1)); cap = _env_int("AQUA_AGENT_MAX_PROPOSALS", 12); dropped = max(0, len(props) - cap); props = props[:cap]
        if dropped: T("decide", None, f"{dropped} lower-priority task(s) held back (cap {cap} per run)")
        flagged = [f for f in findings if f["alert"] != "NORMAL" or f["changes"]]; note, md_ = _note(findings, props), mode()
        with LOCK:
            db = conn(); cur = db.execute("INSERT INTO agent_runs(ts,trigger,mode,status,summary,findings,trace,note,ms,proposals) VALUES(?,?,?,?,?,?,?,?,?,?)",
                                          (ts, trigger, md_ if note[1] else "rules", "ok", "", json.dumps(findings), "[]", note[0], 0, len(props))); rid = cur.lastrowid
            for p in props: db.execute("INSERT INTO agent_proposals(run_id,ts,city_id,kind,severity,title,body_en,body_te,payload,status,dedupe) VALUES(?,?,?,?,?,?,?,?,?,'pending',?)", (rid, ts, p["city_id"], p["kind"], p["severity"], p["title"], p["body_en"], p["body_te"], json.dumps(p["payload"]), p["dedupe"]))
            db.execute("UPDATE agent_predictions SET run_id=? WHERE run_id IS NULL", (rid,)); db.commit()
        done, held = _auto_execute(rid, trace); nt = _report(rid, done)
        if nt: trace.append(dict(step="notify", city=None, detail=nt))
        waiting = conn().execute("SELECT COUNT(*) FROM agent_proposals WHERE run_id=? AND status='pending'", (rid,)).fetchone()[0]; unver = sum(1 for p in done if p.get("_verified") is False)
        summary = f"{len(findings)} cities observed, {len(flagged)} need attention, {len(props)} task(s) created: {len(done)} executed automatically{f' ({unver} could not be verified)' if unver else ''}, {waiting} waiting for a human decision."
        with LOCK: conn().execute("UPDATE agent_runs SET summary=?, trace=?, ms=? WHERE id=?", (summary, json.dumps(trace), int((time.perf_counter() - t0) * 1000), rid)); conn().commit()
        _set("last_run", ts); actual = md_ if note[1] else "rules"
        notion_sync.record("Water Watch run", "AI Agent Run", agent="Water Watch", workflow=trigger, started=started, ended=notion_sync.now(), status="Done", reference=f"watch:{rid}", summary=f"Mode: {actual}, autonomy: {autonomy()}. {summary}")
        return dict(id=rid, summary=summary, proposals=len(props), executed=len(done), waiting=waiting, mode=actual, autonomy=autonomy(), note=note[0])
    except Exception as exc:
        notion_sync.record("Water Watch run", "AI Agent Run", agent="Water Watch", workflow=trigger, started=started, ended=notion_sync.now(), status="Failed", summary=type(exc).__name__); raise
    finally: _RUN.release()
# ------------------------------------------------------------ automatic execution (policy + guards + verification)
def _guard(p):
    """Returns (ok, reason). Extra conditions that must hold before the agent may act without a person."""
    cap = _env_int("AQUA_AGENT_AUTO_MAX_PER_DAY", 20)
    if conn().execute("SELECT COUNT(*) FROM agent_proposals WHERE auto=1 AND executed_at>?", (_iso(_now() - dt.timedelta(hours=24)),)).fetchone()[0] >= cap: return False, f"daily limit of {cap} automatic actions reached"
    if p["kind"] == "advisory":                                                                    # public-facing: the strictest rule
        ob = _last_obs(p["city_id"])
        if not ob or (dt.date.today() - dt.date.fromisoformat(ob["date"])).days > _env_int("AQUA_AGENT_STALE_DAYS", 10): return False, "this city's level is not backed by a fresh official reading"
        if gate.city_trust(p["city_id"]) != "VALIDATED" and not allow_unvalidated(): return False, "the model is not validated; an administrator can allow automatic public advisories knowingly"
    return True, ""
def _verify(p):
    """Did the action really have its effect? Returns (True/False, note)."""
    c = conn(); r = c.execute("SELECT result FROM agent_proposals WHERE id=?", (p["id"],)).fetchone(); res = (r["result"] if r else "") or ""
    if p["kind"] == "advisory": ok = c.execute("SELECT 1 FROM public_notices WHERE proposal_id=?", (p["id"],)).fetchone() is not None; return ok, "notice is on the public board" if ok else "notice NOT found on the public board"
    if p["kind"] == "action":
        m = re.search(r"#(\d+)", res); ok = bool(m) and c.execute("SELECT 1 FROM action_items WHERE id=?", (int(m.group(1)),)).fetchone() is not None; return ok, "task is in the action tracker" if ok else "task NOT found in the action tracker"
    if p["kind"] == "escalation": ok = res.startswith("sent to") and not res.startswith("sent to 0"); return ok, "message delivered or dry-run logged" if ok else "no delivery recorded"
    if p["kind"] == "standdown": ok = c.execute("SELECT 1 FROM public_notices WHERE city_id=? AND expires>?", (p["city_id"], _iso())).fetchone() is None; return ok, "no public notice left for this city" if ok else "a public notice is still live"
    if p["kind"] == "data": ok = "UPDATED" in res or "SKIPPED" in res; return ok, res
    return True, "filed"
def _auto_execute(rid, trace):
    lvl = autonomy(); done, held = [], []
    rows = [dict(r) for r in conn().execute("SELECT * FROM agent_proposals WHERE run_id=? AND status='pending' ORDER BY CASE severity WHEN 'CRITICAL' THEN 0 WHEN 'HIGH RISK' THEN 1 ELSE 2 END, id", (rid,))]
    for p in rows:
        if p["kind"] not in AUTO_KINDS[lvl]:
            trace.append(dict(step="route", city=p["city_id"], detail=f"{p['kind']} waits for a human ({lvl} policy): {p['title']}")); continue
        ok, why = _guard(p)
        if not ok:
            with LOCK: conn().execute("UPDATE agent_proposals SET held_reason=? WHERE id=?", (why, p["id"])); conn().commit()
            trace.append(dict(step="guard", city=p["city_id"], detail=f"held for a human: {p['title']} ({why})")); held.append(p); continue
        r = decide(p["id"], True, f"agent:{lvl}", "automatic by policy", auto=True)
        trace.append(dict(step="act", city=p["city_id"], detail=f"{p['kind']} {r['status']} automatically: {r.get('result', '')}"))
        if r["status"] != "executed": continue
        with LOCK: ok2, note = _verify(p); conn().execute("UPDATE agent_proposals SET verified=? WHERE id=?", (1 if ok2 else 0, p["id"])); conn().commit()
        trace.append(dict(step="verify", city=p["city_id"], detail=("verified: " if ok2 else "NOT verified: ") + note)); p["_verified"] = ok2; done.append(p)
    return done, held
def _report(rid, done):
    """The agent's only self-started message: ONE short note to STAFF recipients covering what it did and what waits for a person. Publishes nothing. At most one per 2 hours."""
    if os.environ.get("AQUA_AGENT_NOTIFY", "1") == "0": return None
    serious_done = [p for p in done if p["kind"] in ("advisory", "escalation", "action", "standdown")]
    waiting = [dict(r) for r in conn().execute("SELECT city_id,kind,severity,title FROM agent_proposals WHERE run_id=? AND status='pending'", (rid,)) if RANK.get(r["severity"], 0) >= 2]
    if not serious_done and not waiting: return None
    last = _state("last_notify")
    if last and (_now() - dt.datetime.fromisoformat(last)).total_seconds() < 2 * 3600: return "staff note skipped (one already sent in the last 2 hours)"
    nm = lambda p: CITIES[p["city_id"]]["name"] + " " + p["kind"]; parts = []
    if serious_done: parts.append("Done automatically: " + ", ".join(sorted({nm(p) for p in serious_done})) + ".")
    if waiting: parts.append(f"{len(waiting)} task(s) need a human decision (" + ", ".join(sorted({CITIES[p['city_id']]['name'] + ' ' + p['severity'] for p in waiting})) + "). Nothing public is published until a person approves.")
    text = f"[AQUAFORECAST Water Watch, {autonomy()}] " + " ".join(parts) + " Model not yet validated. Open the Water Watch tab."
    to, _ = alerts.recipients(); to = to or ["(no recipient configured: dry run)"]; ok = sum(1 for t in to if alerts.send_one(t, text)[0]); _set("last_notify", _iso())
    return f"staff note sent to {ok} of {len(to)} recipient(s)"
def _short(r): return json.loads(json.dumps(r, default=str))
def _expire():
    cut = _iso(_now() - dt.timedelta(days=_env_int("AQUA_AGENT_EXPIRE_DAYS", 5)))
    n = conn().execute("UPDATE agent_proposals SET status='expired' WHERE status='pending' AND ts<?", (cut,)).rowcount; conn().commit(); return n
def _note(findings, props):
    bad = [f for f in findings if f["alert"] != "NORMAL" or f["changes"]]
    base = (f"{len(bad)} of {len(findings)} cities need attention: " + "; ".join(f"{f['city']} {f['alert']} ({f['days']} days)" + (f", {'; '.join(f['changes'])}" if f["changes"] else "") for f in bad) + ". " if bad else "All cities are NORMAL and unchanged. ") + "The model is UNVALIDATED, so dates are indicative."
    if not os.environ.get("ANTHROPIC_API_KEY"): return base, False
    try:
        r = agent._post(dict(model=agent.MODEL(), max_tokens=300, system=agent.SYSTEM + " Write a 3-sentence analyst note on this run for the duty officer. Use only the numbers given.", messages=[dict(role="user", content=json.dumps(dict(findings=findings, proposals=[p["title"] for p in props])))]))
        txt = "".join(b.get("text", "") for b in r.get("content", []) if b.get("type") == "text").strip(); return (txt or base), bool(txt)
    except Exception: return base, False
def prediction(cid, s):
    since = _iso(_now() - dt.timedelta(hours=12))
    if conn().execute("SELECT 1 FROM agent_predictions WHERE city_id=? AND ts>?", (cid, since)).fetchone() or s["level_now_pct"] is None: return
    num = 999 if "more" in str(s["days_to_failure"]) else int(s["days_to_failure"]); due = (dt.date.today() + dt.timedelta(days=_env_int("AQUA_AGENT_CHECK_DAYS", 14))).isoformat()
    with LOCK: conn().execute("INSERT INTO agent_predictions(run_id,ts,city_id,level_pct,predicted_days,due) VALUES(NULL,?,?,?,?,?)", (_iso(), cid, s["level_now_pct"], num, due)); conn().commit()
# ------------------------------------------------------------ outcomes
def check_outcomes(today=None):
    today = today or dt.date.today(); out = dict(checked=0, closed_no_data=0)
    with LOCK:
        db = conn(); rows = [dict(r) for r in db.execute("SELECT * FROM agent_predictions WHERE checked_at IS NULL AND due<=?", (today.isoformat(),))]
        for r in rows:
            made = dt.datetime.fromisoformat(r["ts"]).date(); due = dt.date.fromisoformat(r["due"]); c = CITIES.get(r["city_id"])
            ob = db.execute("SELECT date,storage_pct FROM reservoir_observations WHERE city_id=? AND date>? ORDER BY ABS(julianday(date)-julianday(?)) LIMIT 1", (r["city_id"], made.isoformat(), r["due"])).fetchone()
            if not ob or abs((dt.date.fromisoformat(ob["date"]) - due).days) > 7:
                if (today - due).days > 7: db.execute("UPDATE agent_predictions SET checked_at=?, verdict='NO DATA' WHERE id=?", (_iso(), r["id"])); out["closed_no_data"] += 1
                continue
            n = (dt.date.fromisoformat(ob["date"]) - made).days; p = E.params(c, "now"); p["r0"] = r["level_pct"] / 100; model = E.simulate(c, p)["reserve_pct"][min(n, E.TM)]; err = model - ob["storage_pct"]
            v = "CLOSE" if abs(err) <= 3 else ("MODEL TOO PESSIMISTIC" if err < 0 else "MODEL TOO OPTIMISTIC")
            db.execute("UPDATE agent_predictions SET checked_at=?, observed_level_pct=?, modeled_level_pct=?, error_pts=?, verdict=? WHERE id=?", (_iso(), ob["storage_pct"], round(model, 2), round(err, 2), v, r["id"])); out["checked"] += 1
        db.commit()
    return out
def scoreboard():
    rows = [dict(r) for r in conn().execute("SELECT * FROM agent_predictions ORDER BY id DESC LIMIT 60")]; done = [r for r in rows if r["verdict"] and r["verdict"] != "NO DATA"]
    cnt = {}
    for r in done: cnt[r["verdict"]] = cnt.get(r["verdict"], 0) + 1
    return dict(total=len(rows), pending=sum(1 for r in rows if not r["checked_at"]), checked=len(done), no_data=sum(1 for r in rows if r["verdict"] == "NO DATA"), verdicts=cnt,
                mean_abs_error_pts=round(sum(abs(r["error_pts"]) for r in done) / len(done), 2) if done else None, recent=rows[:15],
                note="Each prediction is compared with the next real reservoir reading near its due date. This is how the agent's warnings get audited; it needs live readings to accumulate.")
# ------------------------------------------------------------ human decision + allow-listed actions
def _actor(who): return "Water Watch agent (automatic)" if str(who).startswith("agent:") else f"Water Watch agent, approved by {who}"
def _x_advisory(p, who):
    ex = (_now() + dt.timedelta(days=int(os.environ.get("AQUA_NOTICE_DAYS", "7") or 7))).isoformat(timespec="seconds")
    conn().execute("INSERT INTO public_notices(ts,city_id,severity,text_en,text_te,approved_by,proposal_id,expires) VALUES(?,?,?,?,?,?,?,?)", (_iso(), p["city_id"], p["severity"], p["body_en"], p["body_te"], who, p["id"], ex)); return f"published on the public notice board until {ex[:10]} (Telugu text is a draft and needs native-speaker review)"
def _x_escalation(p, who):
    if conn().execute("SELECT COUNT(*) FROM agent_proposals WHERE kind='escalation' AND status='executed' AND executed_at>?", (_iso(_now() - dt.timedelta(hours=1)),)).fetchone()[0] >= 5: raise PermissionError("limit reached: at most 5 escalation sends per hour")
    to, _ = alerts.recipients(); to = to or ["(no recipient configured: dry run)"]; ok = 0; det = []
    for t in to:
        good, d = alerts.send_one(t, p["body_en"]); ok += good; det.append(d)
    if not ok and alerts.live(): raise RuntimeError("delivery failed: " + "; ".join(det)[:200])
    return f"sent to {ok} of {len(to)} recipient(s) via {alerts.LABEL.get(alerts.provider(), alerts.provider())}: {det[0] if det else ''}"
def _x_action(p, who):
    pl = json.loads(p["payload"]); extras._init()
    cur = conn().execute("INSERT INTO action_items(city_id,created,title,owner,lead_days,status) VALUES(?,?,?,?,?,'todo')", (p["city_id"], _iso(), pl["remedy"] + f" (start by {pl['latest_start']})", _actor(who), pl.get("lead_days", 0))); return f"added to the action tracker as #{cur.lastrowid}"
def _x_data(p, who):
    r = apres.check({p["city_id"]}, force=True)                                   # the agent really re-reads the reservoir sources (runs outside the database lock)
    if r == "FAILED": raise RuntimeError("could not read the reservoir pages (see Data & Sources)")
    return f"re-read the reservoir sources for this city: {r}"
def _x_brief(p, who): return "brief filed (download it from the proposal)"
def _x_standdown(p, who):
    now = _iso(); c = conn(); n = c.execute("UPDATE public_notices SET expires=? WHERE city_id=? AND expires>?", (now, p["city_id"], now)).rowcount
    m = c.execute("UPDATE agent_proposals SET status='expired', decision_note='stand-down: city is back to NORMAL' WHERE city_id=? AND status='pending' AND id!=?", (p["city_id"], p["id"])).rowcount
    return f"withdrew {n} public notice(s) and cleared {m} waiting task(s)"
EXEC = dict(advisory=_x_advisory, escalation=_x_escalation, action=_x_action, data=_x_data, brief=_x_brief, standdown=_x_standdown)          # the ONLY things an approval or the policy can do
def decide(pid, approve, who, note="", auto=False):
    with LOCK:
        db = conn(); r = db.execute("SELECT * FROM agent_proposals WHERE id=?", (pid,)).fetchone()
        if not r: raise LookupError("no such proposal")
        if r["status"] != "pending": raise ValueError(f"already {r['status']}")
        p = dict(r)
        if not approve:
            db.execute("UPDATE agent_proposals SET status='rejected', decided_by=?, decided_at=?, decision_note=? WHERE id=?", (who, _iso(), note[:300], pid)); db.commit(); _mirror("Task rejected", p, who, "Done"); return dict(status="rejected")
        fn = EXEC.get(p["kind"])
        if fn and p["kind"] in NETWORK_KINDS:                                      # claim it, then do the slow work outside the lock
            db.execute("UPDATE agent_proposals SET status='running', decided_by=?, decided_at=? WHERE id=?", (who, _iso(), pid)); db.commit()
    if fn and p["kind"] in NETWORK_KINDS:
        try: res, st = fn(p, who), "executed"
        except Exception as e: res, st = f"failed: {e}", "failed"
        with LOCK: conn().execute("UPDATE agent_proposals SET status=?, decision_note=?, executed_at=?, result=?, auto=? WHERE id=?", (st, note[:300], _iso() if st == "executed" else None, res[:300], 1 if auto else 0, pid)); conn().commit()
    else:
        with LOCK:
            try:
                if not fn: raise PermissionError(f"'{p['kind']}' is not an allowed action")
                res = fn(p, who); st = "executed"
            except Exception as e: res, st = f"failed: {e}", "failed"
            conn().execute("UPDATE agent_proposals SET status=?, decided_by=?, decided_at=?, decision_note=?, executed_at=?, result=?, auto=? WHERE id=?", (st, who, _iso(), note[:300], _iso() if st == "executed" else None, res[:300], 1 if auto else 0, pid)); conn().commit()
    _mirror("Task executed" if st == "executed" else "Task failed", p, who, "Done" if st == "executed" else "Failed", res); return dict(status=st, result=res)
def undo(pid, who):
    """Reverse an executed task where that is possible. A sent message cannot be recalled."""
    with LOCK:
        db = conn(); r = db.execute("SELECT * FROM agent_proposals WHERE id=?", (pid,)).fetchone()
        if not r: raise LookupError("no such proposal")
        p = dict(r)
        if p["status"] != "executed": raise ValueError(f"only an executed task can be undone (this one is {p['status']})")
        k = p["kind"]
        if k == "escalation": raise PermissionError("a message that was already sent cannot be recalled")
        if k == "standdown": raise PermissionError("a stand-down cannot be undone; run the agent again if the city needs a new notice")
        if k == "advisory": db.execute("UPDATE public_notices SET expires=? WHERE proposal_id=?", (_iso(), pid)); how = "public notice withdrawn"
        elif k == "action":
            m = re.search(r"#(\d+)", p["result"] or ""); row = db.execute("SELECT status FROM action_items WHERE id=?", (int(m.group(1)),)).fetchone() if m else None
            if row and row["status"] != "todo": raise PermissionError("the task was already started in the action tracker; change it there")
            if m: db.execute("DELETE FROM action_items WHERE id=?", (int(m.group(1)),))
            how = "task removed from the action tracker"
        else: how = "marked as undone"
        db.execute("UPDATE agent_proposals SET status='undone', decision_note=?, result=? WHERE id=?", (f"undone by {who}", ((p["result"] or "") + f" | UNDONE: {how}")[:300], pid)); db.commit()
    _mirror("Task undone", p, who, "Done", how); return dict(status="undone", result=how)
def _mirror(title, p, who, status, detail=""):
    try:
        notion_sync.record(title, "Task", status=status, reference=f"proposal:{p['id']}", summary=f"{p['kind']} for {p['city_id']} ({'automatic' if str(who).startswith('agent:') else 'by a person'})")
    except Exception: pass
# ------------------------------------------------------------ scheduling
def scheduled(cities=None):
    if os.environ.get("AQUA_AGENT_SCHEDULE", "1") == "0" or not enabled(): return "OFF"
    with LOCK:
        last = _state("last_run"); lo = conn().execute("SELECT MAX(uploaded_at) FROM reservoir_observations").fetchone()[0]
    hours = float(os.environ.get("AQUA_AGENT_HOURS") or 6); due = not last or (_now() - dt.datetime.fromisoformat(last)).total_seconds() >= hours * 3600
    event = bool(last and lo and lo > last)
    if not (due or event): return "SKIPPED"
    try: run_once("event" if event and not due else "schedule"); check_outcomes(); return "RAN"
    except RuntimeError: return "BUSY"
# ------------------------------------------------------------ API
def _row(r, full=False):
    d = dict(r)
    for k in ("findings", "trace", "payload"):
        if k in d and d[k] is not None and (full or k == "payload"):
            try: d[k] = json.loads(d[k])
            except Exception: pass
        elif k in d and not full and k != "payload": d.pop(k)
    return d
@router.get("/api/watch/status")
def w_status(who=Depends(auth.require("viewer"))):
    c = conn(); last = c.execute("SELECT id,ts,trigger,mode,summary,proposals FROM agent_runs ORDER BY id DESC LIMIT 1").fetchone()
    return dict(enabled=enabled(), mode=mode(), schedule=os.environ.get("AQUA_AGENT_SCHEDULE", "1") != "0", every_hours=float(os.environ.get("AQUA_AGENT_HOURS") or 6), last_run=dict(last) if last else None,
                pending=c.execute("SELECT COUNT(*) FROM agent_proposals WHERE status='pending'").fetchone()[0], allowed_actions=sorted(EXEC), model_trust=gate.status()["trust"],
                autonomy=autonomy(), policy=policy(), allow_unvalidated_public=allow_unvalidated(), auto_today=c.execute("SELECT COUNT(*) FROM agent_proposals WHERE auto=1 AND executed_at>?", (_iso(_now() - dt.timedelta(hours=24)),)).fetchone()[0],
                auto_daily_cap=_env_int("AQUA_AGENT_AUTO_MAX_PER_DAY", 20),
                rules={"supervised": "Supervised: the agent creates tasks; nothing runs until a person approves it.",
                       "assisted": "Assisted: internal tasks run by themselves (action tracker, staff alert, data refresh, brief, stand-down). Public advisories wait for a person.",
                       "autonomous": "Autonomous: every task runs by itself. A public advisory is still held unless the reading is fresh and official and the model is validated, or an administrator knowingly allowed it."}[autonomy()])
@router.post("/api/watch/run")
def w_run(request: Request, who=Depends(auth.require("officer"))):
    request.state.audit_detail = "agent run (manual)"
    try: r = run_once("manual")
    except PermissionError as e: raise HTTPException(423, str(e))
    except RuntimeError as e: raise HTTPException(409, str(e))
    check_outcomes(); return r
class Switch(BaseModel): enabled: bool
@router.post("/api/watch/enabled")
def w_enabled(b: Switch, request: Request, who=Depends(auth.require("admin"))):
    request.state.audit_detail = "agent " + ("on" if b.enabled else "OFF (kill switch)"); _set("enabled", "1" if b.enabled else "0")
    try: notion_sync.record("Water Watch " + ("switched ON" if b.enabled else "KILL SWITCH"), "Task", status="Done", reference=f"watch-switch:{uuid_hex()}", summary="administrator changed the agent switch")
    except Exception: pass
    return dict(enabled=b.enabled)
class Autonomy(BaseModel): level: str = Field(..., max_length=14); allow_unvalidated_public: bool | None = None
@router.post("/api/watch/autonomy")
def w_autonomy(b: Autonomy, request: Request, who=Depends(auth.require("admin"))):
    if b.level not in LEVELS: raise HTTPException(422, "level must be supervised, assisted or autonomous")
    request.state.audit_detail = f"agent autonomy -> {b.level}" + (f", unvalidated public advisories {'ALLOWED' if b.allow_unvalidated_public else 'not allowed'}" if b.allow_unvalidated_public is not None else "")
    _set("autonomy", b.level)
    if b.allow_unvalidated_public is not None: _set("allow_unvalidated_public", "1" if b.allow_unvalidated_public else "0")
    try: notion_sync.record(f"Water Watch autonomy: {b.level}", "Task", status="Done", reference=f"watch-autonomy:{uuid_hex()}", summary=f"administrator set autonomy to {b.level}")
    except Exception: pass
    return dict(autonomy=autonomy(), policy=policy(), allow_unvalidated_public=allow_unvalidated())
@router.get("/api/watch/runs")
def w_runs(limit: int = 15, who=Depends(auth.require("viewer"))): return dict(runs=[_row(r) for r in conn().execute("SELECT id,ts,trigger,mode,status,summary,note,ms,proposals FROM agent_runs ORDER BY id DESC LIMIT ?", (max(1, min(limit, 100)),))])
@router.get("/api/watch/runs/{rid}")
def w_run_detail(rid: int, who=Depends(auth.require("viewer"))):
    r = conn().execute("SELECT * FROM agent_runs WHERE id=?", (rid,)).fetchone()
    if not r: raise HTTPException(404, "no such run")
    return _row(r, full=True)
@router.get("/api/watch/proposals")
def w_props(status: str = "pending", city: str | None = None, limit: int = 50, who=Depends(auth.require("viewer"))):
    q = "SELECT * FROM agent_proposals" + (" WHERE status=?" if status != "all" else " WHERE ?='all'"); a = [status]
    if city: q += " AND city_id=?"; a.append(city)
    rows = [_row(r) for r in conn().execute(q + " ORDER BY CASE severity WHEN 'CRITICAL' THEN 0 WHEN 'HIGH RISK' THEN 1 ELSE 2 END, CASE kind WHEN 'escalation' THEN 0 WHEN 'advisory' THEN 1 WHEN 'action' THEN 2 WHEN 'data' THEN 3 ELSE 4 END, id DESC LIMIT ?", (*a, max(1, min(limit, 200))))]
    return dict(proposals=rows, count=len(rows))
class Decision(BaseModel): note: str = Field("", max_length=300)
def _dec(pid, approve, b, request, who):
    request.state.audit_detail = f"proposal {pid} {'approved' if approve else 'rejected'}"
    try: return decide(pid, approve, who["user"], b.note)
    except LookupError as e: raise HTTPException(404, str(e))
    except ValueError as e: raise HTTPException(409, str(e))
@router.post("/api/watch/proposals/{pid}/approve")
def w_approve(pid: int, b: Decision, request: Request, who=Depends(auth.require("officer"))): return _dec(pid, True, b, request, who)
@router.post("/api/watch/proposals/{pid}/reject")
def w_reject(pid: int, b: Decision, request: Request, who=Depends(auth.require("officer"))): return _dec(pid, False, b, request, who)
@router.post("/api/watch/proposals/{pid}/undo")
def w_undo(pid: int, request: Request, who=Depends(auth.require("officer"))):
    request.state.audit_detail = f"proposal {pid} undo"
    try: return undo(pid, who["user"])
    except LookupError as e: raise HTTPException(404, str(e))
    except ValueError as e: raise HTTPException(409, str(e))
    except PermissionError as e: raise HTTPException(409, str(e))
@router.get("/api/watch/outcomes")
def w_outcomes(who=Depends(auth.require("viewer"))): return scoreboard()
@router.post("/api/watch/outcomes/check")
def w_check(request: Request, who=Depends(auth.require("officer"))): request.state.audit_detail = "agent outcome check"; return check_outcomes()
@router.get("/api/public/notices")
def notices(city: str | None = None):
    q = "SELECT ts,city_id,severity,text_en,text_te FROM public_notices WHERE expires>?" + (" AND city_id=?" if city else "") + " ORDER BY id DESC LIMIT 30"
    return dict(notices=[dict(r) for r in conn().execute(q, (_iso(),) + ((city,) if city else ()))], disclaimer="Prototype decision-support notices approved by a staff member. Not an official Government of Andhra Pradesh notice.")
