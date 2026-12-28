"""Security layer: rate limiting, response headers, request size cap, /api/v1 alias, tamper-evident audit log, metrics, JSON logs."""
import os, re, time, json, hashlib, secrets, logging, threading, datetime as dt
from collections import defaultdict, deque
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse
from . import notion_sync
from .db import conn, LOCK
from . import auth

log = logging.getLogger("aquaforecast")
START = time.time()

def _int(name, d):
    try: return int(os.environ.get(name, d))
    except ValueError: return d
def rate_on(): return os.environ.get("AQUA_RATE", "1") != "0"

# ---------- JSON logging ----------
class JsonFmt(logging.Formatter):
    def format(self, r):
        d = {"ts": dt.datetime.fromtimestamp(r.created, dt.timezone.utc).isoformat(timespec="milliseconds"), "level": r.levelname, "logger": r.name, "msg": r.getMessage()}
        if r.exc_info: d["exc"] = self.formatException(r.exc_info)
        return json.dumps(d, ensure_ascii=False)
def setup_logging():
    if os.environ.get("AQUA_LOG_JSON", "1") == "0": return
    root = logging.getLogger()
    if any(isinstance(h.formatter, JsonFmt) for h in root.handlers): return
    h = logging.StreamHandler(); h.setFormatter(JsonFmt()); root.handlers = [h]; root.setLevel(os.environ.get("AQUA_LOG_LEVEL", "INFO"))

# ---------- metrics ----------
class Metrics:
    def __init__(s): s.l = threading.Lock(); s.req = defaultdict(int); s.sec = 0.0; s.n = 0; s.limited = 0; s.authfail = 0
    def observe(s, method, status, secs):
        with s.l: s.req[(method, f"{status // 100}xx")] += 1; s.sec += secs; s.n += 1; s.authfail += status in (401, 403)
    def limit(s):
        with s.l: s.limited += 1
METRICS = Metrics()
def metrics_text(poller=None):
    L = ["# TYPE aqua_http_requests_total counter"]
    with METRICS.l:
        L += [f'aqua_http_requests_total{{method="{m}",status="{c}"}} {n}' for (m, c), n in sorted(METRICS.req.items())]
        L += ["# TYPE aqua_http_request_seconds_sum counter", f"aqua_http_request_seconds_sum {METRICS.sec:.4f}", f"aqua_http_request_seconds_count {METRICS.n}",
              "# TYPE aqua_rate_limited_total counter", f"aqua_rate_limited_total {METRICS.limited}", "# TYPE aqua_auth_denied_total counter", f"aqua_auth_denied_total {METRICS.authfail}"]
    L += ["# TYPE aqua_uptime_seconds gauge", f"aqua_uptime_seconds {time.time() - START:.0f}"]
    try:
        n_open = conn().execute("SELECT COUNT(*) FROM incidents WHERE status!='RESOLVED'").fetchone()[0]
        L += ["# TYPE aqua_open_incidents gauge", f"aqua_open_incidents {n_open}"]
    except Exception: pass
    for k, v in (poller or {}).items():
        if k.startswith("_"): continue
        n = k.replace('"', ""); L += [f'aqua_job_runs_total{{job="{n}"}} {v.get("runs", 0)}', f'aqua_job_failing{{job="{n}"}} {1 if v.get("last_error") else 0}']
    return "\n".join(L) + "\n"

# ---------- tamper-evident audit log (each row hashes the previous one) ----------
def _h(prev, ts, user, role, ip, method, path, status, detail): return hashlib.sha256("|".join([prev, ts, user, role, ip, method, path, str(status), detail]).encode()).hexdigest()
def audit(user, role, ip, method, path, status, detail=""):
    ts = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"); user, role, ip, detail = user or "-", role or "-", ip or "-", (detail or "")[:200]
    with LOCK:
        db = conn(); r = db.execute("SELECT hash FROM audit_log ORDER BY id DESC LIMIT 1").fetchone(); prev = r["hash"] if r else "GENESIS"
        db.execute("INSERT INTO audit_log(ts,username,role,ip,method,path,status,detail,prev_hash,hash) VALUES(?,?,?,?,?,?,?,?,?,?)",
                   (ts, user, role, ip, method, path[:200], status, detail, prev, _h(prev, ts, user, role, ip, method, path[:200], status, detail))); db.commit()
def audit_rows(limit=100):
    return [dict(r) for r in conn().execute("SELECT id,ts,username,role,ip,method,path,status,detail FROM audit_log ORDER BY id DESC LIMIT ?", (max(1, min(limit, 500)),))]
def verify_chain():
    prev, n = "GENESIS", 0
    with LOCK:
        for r in conn().execute("SELECT * FROM audit_log ORDER BY id"):
            n += 1
            if r["prev_hash"] != prev or r["hash"] != _h(prev, r["ts"], r["username"], r["role"], r["ip"], r["method"], r["path"], r["status"], r["detail"] or ""):
                return dict(ok=False, checked=n, first_bad_id=r["id"])
            prev = r["hash"]
    return dict(ok=True, checked=n, first_bad_id=None)

# ---------- rate limiting ----------
class Limiter:
    def __init__(s): s.b = defaultdict(deque); s.l = threading.Lock(); s.gc = 0
    def hit(s, key, limit, window=60.0):
        now = time.monotonic()
        with s.l:
            q = s.b[key]
            while q and now - q[0] > window: q.popleft()
            if len(q) >= limit: return False
            q.append(now); s.gc += 1
            if s.gc > 5000:
                s.gc = 0
                for k in [k for k, v in s.b.items() if not v or now - v[-1] > window]: del s.b[k]
            return True
LIM = Limiter()
def client_ip(request):
    if os.environ.get("AQUA_TRUST_PROXY") == "1":
        x = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
        if x: return x[:64]
    return request.client.host if request.client else "-"

CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob: https://tile.openstreetmap.org; "
       "connect-src 'self' https://api.open-meteo.com https://ntfy.sh; media-src 'self' blob: data:; font-src 'self' data:; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'")
NO_CSP = ("/docs", "/redoc", "/openapi.json")
READ = ("GET", "HEAD", "OPTIONS")
OPEN_API = ("/api/auth/", "/api/public/", "/api/cap/", "/api/health")          # reachable without signing in even when AQUA_REQUIRE_LOGIN=1
RID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

class SecurityMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        sc = request.scope; path = sc["path"]
        if path == "/api/v1" or path.startswith("/api/v1/"):           # versioned alias: /api/v1/x behaves exactly like /api/x
            sc["path"] = path = "/api" + path[7:]; sc["raw_path"] = path.encode()
        api = path.startswith("/api/"); ip = client_ip(request); method = request.method; t0 = time.perf_counter()
        rid = request.headers.get("x-request-id", ""); rid = rid if RID.match(rid) else secrets.token_hex(8)
        resp = None
        if api and rate_on():
            if path == "/api/auth/login": ok = LIM.hit(("login", ip), _int("AQUA_RATE_LOGIN", 10))
            elif method in READ: ok = LIM.hit(("r", ip), _int("AQUA_RATE_READ", 600))
            else: ok = LIM.hit(("w", ip), _int("AQUA_RATE_WRITE", 60))
            if not ok: METRICS.limit(); resp = JSONResponse({"detail": "too many requests: slow down and retry in a minute"}, 429, headers={"Retry-After": "60"})
        if resp is None and api and auth.require_login() and auth.mode() == "enforced" and not path.startswith(OPEN_API) and not auth.identity(request):
            resp = JSONResponse({"detail": "sign in required"}, 401, headers={"WWW-Authenticate": "Bearer"})
        cl = request.headers.get("content-length", "")
        if resp is None and cl.isdigit() and int(cl) > _int("AQUA_MAX_BODY", 1_000_000): resp = JSONResponse({"detail": "request body too large"}, 413)
        if resp is None:
            try: resp = await call_next(request)
            except Exception:
                log.exception("unhandled error on %s %s (request %s)", method, path, rid)
                resp = JSONResponse({"detail": "internal error", "request_id": rid}, 500)
        h = resp.headers
        h["X-Request-ID"] = rid; h["X-Content-Type-Options"] = "nosniff"; h["X-Frame-Options"] = "DENY"; h["Referrer-Policy"] = "no-referrer"
        h["Permissions-Policy"] = "geolocation=(), camera=(), microphone=(self), payment=()"; h["Cross-Origin-Opener-Policy"] = "same-origin"
        if path not in NO_CSP: h["Content-Security-Policy"] = CSP
        if api: h["Cache-Control"] = "no-store"
        if request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https": h["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        st = resp.status_code; METRICS.observe(method, st, time.perf_counter() - t0)
        if api and (method not in READ or st in (401, 403, 429)):
            try:
                i = getattr(request.state, "ident", None) or auth.identity(request) or {}
                audit(i.get("user"), i.get("role"), ip, method, path, st, getattr(request.state, "audit_detail", ""))
            except Exception: log.exception("audit write failed")
        login_actions = {
            "/api/auth/login": "Sign In", "/api/auth/logout": "Sign Out", "/api/auth/signup": "Sign Up",
        }
        if method == "POST" and path in login_actions:
            outcome = "Succeeded" if 200 <= st < 300 else "Denied" if st in (403, 429) else "Failed"
            notion_sync.record(login_actions[path], "Login Event", action=login_actions[path],
                               outcome=outcome, account=getattr(request.state, "notion_account", None),
                               summary=f"HTTP {st}")
        return resp
