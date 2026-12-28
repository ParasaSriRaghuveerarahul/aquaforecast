"""Sign-in, roles and sessions (standard library only).

Roles (each includes the ones below it):  viewer < officer < engineer < admin
  viewer   read everything private to staff (incident list is officer+, see below)
  officer  acknowledge / resolve red-alert incidents, send the demo alert, run feed checks and diagnostics
  engineer upload reservoir level data
  admin    manage users, read the audit log, take backups, send the alert-delivery test

Passwords: PBKDF2-HMAC-SHA256 (240,000 rounds, per-user salt). Sessions: HMAC-signed token in an HttpOnly, SameSite=Strict cookie
(or an Authorization: Bearer header for API clients). A role change, disable or password change takes effect immediately.
AQUA_AUTH=open turns sign-in off for a local demo (the UI shows a banner); anything else enforces it (the default).
"""
import os, hmac, hashlib, base64, json, time, secrets, re, logging, datetime as dt
from fastapi import APIRouter, HTTPException, Request, Response, Depends
from pydantic import BaseModel, Field
from . import notion_sync
from .db import conn, LOCK

log = logging.getLogger("aquaforecast")
ROLES = {"viewer": 1, "officer": 2, "engineer": 3, "admin": 4}
COOKIE = "aq_session"
router = APIRouter()

def mode(): return "open" if os.environ.get("AQUA_AUTH", "enforced").strip().lower() in ("open", "0", "off", "demo") else "enforced"
def _iters():
    try: return max(1000, int(os.environ.get("AQUA_PBKDF2_ITERS", "240000")))
    except ValueError: return 240000
def session_hours():
    try: return max(0.25, float(os.environ.get("AQUA_SESSION_HOURS", "8")))
    except ValueError: return 8.0
def _now(): return dt.datetime.now(dt.timezone.utc)
def _iso(t): return t.isoformat(timespec="seconds")

def hash_pw(pw):
    salt = secrets.token_bytes(16); it = _iters()
    return f"pbkdf2${it}${salt.hex()}${hashlib.pbkdf2_hmac('sha256', pw.encode(), salt, it).hex()}"
def check_pw(pw, stored):
    try:
        _, it, salt, h = stored.split("$")
        return hmac.compare_digest(hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), int(it)).hex(), h)
    except Exception: return False
_DUMMY = None
def _dummy():
    global _DUMMY
    if _DUMMY is None: _DUMMY = hash_pw("not-a-real-password")
    return _DUMMY
def policy(pw):
    """Returns a problem description, or None when the password is acceptable."""
    if len(pw) < 10: return "password must be at least 10 characters"
    if not re.search(r"[A-Za-z]", pw) or not re.search(r"\d", pw): return "password needs at least one letter and one digit"
    if len(set(pw)) < 5: return "password is too repetitive"
    return None

_SECRET = None
def _secret():
    global _SECRET
    s = os.environ.get("AQUA_SECRET", "").strip()
    if len(s) >= 16: return s.encode()
    if _SECRET is None:
        with LOCK:
            db = conn(); r = db.execute("SELECT value FROM app_meta WHERE key='secret'").fetchone()
            if r: _SECRET = r["value"].encode()
            else: v = secrets.token_hex(32); db.execute("INSERT INTO app_meta VALUES('secret',?)", (v,)); db.commit(); _SECRET = v.encode()
    return _SECRET
def _b64(b): return base64.urlsafe_b64encode(b).rstrip(b"=").decode()
def _unb64(s): return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))
def _sig(body): return _b64(hmac.new(_secret(), body.encode(), hashlib.sha256).digest())
def make_token(user, ver, hours=None):
    exp = int(time.time() + 3600 * (hours or session_hours()))
    body = _b64(json.dumps({"u": user, "v": ver, "e": exp}, separators=(",", ":")).encode())
    return body + "." + _sig(body), exp
def parse_token(tok):
    try:
        body, sig = tok.split(".")
        if not hmac.compare_digest(sig, _sig(body)): return None
        d = json.loads(_unb64(body))
        if d["e"] < time.time(): return None
        r = conn().execute("SELECT role,active,token_ver FROM users WHERE username=?", (d["u"],)).fetchone()
    except Exception: return None
    if not r or not r["active"] or r["token_ver"] != d["v"]: return None
    return {"user": d["u"], "role": r["role"]}          # role comes from the database, so a demotion applies at once

def identity(request):
    if mode() == "open": return {"user": "open-demo", "role": "admin", "via": "open"}
    h = request.headers.get("authorization", "")
    if h.lower().startswith("bearer "): i, via = parse_token(h[7:].strip()), "bearer"
    else:
        t = request.cookies.get(COOKIE); i, via = (parse_token(t) if t else None), "cookie"
    return {**i, "via": via} if i else None

def require(minrole):
    need = ROLES[minrole]
    def dep(request: Request):
        i = identity(request)
        if not i: raise HTTPException(401, "sign in required", headers={"WWW-Authenticate": "Bearer"})
        if i["via"] == "cookie" and request.method not in ("GET", "HEAD", "OPTIONS") and request.headers.get("x-requested-with") != "AQUAFORECAST":
            raise HTTPException(403, "missing X-Requested-With header (cross-site request protection)")
        if ROLES.get(i["role"], 0) < need: raise HTTPException(403, f"requires the '{minrole}' role or higher")
        request.state.ident = i; return i
    return dep

def _https(request): return request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"

def bootstrap():
    """Creates the first admin when there are no users. Password: AQUA_ADMIN_PASSWORD, else a random one printed ONCE in the server log."""
    with LOCK:
        db = conn()
        if db.execute("SELECT COUNT(*) FROM users").fetchone()[0]: return
        name = (os.environ.get("AQUA_ADMIN_USER") or "admin").strip().lower(); pw = os.environ.get("AQUA_ADMIN_PASSWORD", "")
        generated = False
        if not pw or policy(pw):
            if pw: log.warning("AQUA_ADMIN_PASSWORD rejected (%s): generating a random one instead", policy(pw))
            pw = secrets.token_urlsafe(12) + "7"; generated = True
        db.execute("INSERT INTO users(username,pw,role,active,token_ver,created_at) VALUES(?,?,?,?,?,?)", (name, hash_pw(pw), "admin", 1, 0, _iso(_now()))); db.commit()
    if generated: log.warning("FIRST START: admin user '%s' created with generated password: %s  (set AQUA_ADMIN_PASSWORD to choose your own; change it after signing in)", name, pw)
    else: log.info("admin user '%s' created from AQUA_ADMIN_PASSWORD", name)

# ---- optional two-step sign-in (TOTP, RFC 6238: works with any authenticator app) ----
def totp_code(secret, step=None, digits=6):
    step = int(time.time() // 30) if step is None else step
    h = hmac.new(base64.b32decode(secret + "=" * (-len(secret) % 8)), step.to_bytes(8, "big"), "sha1").digest(); o = h[-1] & 15
    return str((int.from_bytes(h[o:o + 4], "big") & 0x7FFFFFFF) % 10 ** digits).zfill(digits)
def totp_check(secret, code, last_step=0):
    """Returns the matching 30-second step (accepts +/-1 step of clock drift), or 0. A step already used is refused, so a code cannot be replayed."""
    code = re.sub(r"\s", "", code or ""); now = int(time.time() // 30)
    for st in (now - 1, now, now + 1):
        if st > last_step and hmac.compare_digest(totp_code(secret, st), code): return st
    return 0
def _fail(db, r, u, now):
    f = r["failed"] + 1; lock = _iso(now + dt.timedelta(minutes=5)) if f >= 5 else None
    db.execute("UPDATE users SET failed=?, locked_until=? WHERE username=?", (0 if lock else f, lock, u)); db.commit()

class Login(BaseModel):
    username: str = Field(..., min_length=1, max_length=64); password: str = Field(..., min_length=1, max_length=256); otp: str | None = Field(None, max_length=12)
def _cookie(response, request, tok):
    response.set_cookie(COOKIE, tok, httponly=True, samesite="strict", secure=_https(request), max_age=int(session_hours() * 3600), path="/")

@router.post("/api/auth/login")
def login(b: Login, request: Request, response: Response):
    u = b.username.strip().lower(); now = _now(); request.state.audit_detail = f"user={u[:40]}"
    with LOCK:
        db = conn(); r = db.execute("SELECT * FROM users WHERE username=?", (u,)).fetchone()
        if r and r["locked_until"] and r["locked_until"] > _iso(now): raise HTTPException(429, "account temporarily locked after repeated failed sign-ins; try again in a few minutes")
        good = check_pw(b.password, r["pw"] if r else _dummy()) and bool(r) and bool(r["active"])        # same work whether or not the user exists
        if not good:
            if r: _fail(db, r, u, now)
            raise HTTPException(401, "wrong username or password")
        if r["totp_on"]:                                                    # password was right; a second factor is required
            if not b.otp: raise HTTPException(401, "one-time code required")
            step = totp_check(r["totp"], b.otp, r["totp_step"])
            if not step:
                _fail(db, r, u, now); raise HTTPException(401, "wrong one-time code")
            db.execute("UPDATE users SET totp_step=? WHERE username=?", (step, u))
        db.execute("UPDATE users SET failed=0, locked_until=NULL, last_login=? WHERE username=?", (_iso(now), u)); db.commit()
        tok, exp = make_token(u, r["token_ver"])
    _cookie(response, request, tok)
    request.state.notion_account = notion_sync.account_id(u)
    return dict(user=u, role=r["role"], token=tok, expires=exp, mode=mode())

# ---- self sign-up: always starts as a read-only viewer; an admin grants higher roles ----
def signup_enabled(): return os.environ.get("AQUA_SIGNUP", "1").strip().lower() not in ("0", "off", "false", "no")
def require_login(): return os.environ.get("AQUA_REQUIRE_LOGIN", "0").strip().lower() in ("1", "on", "true", "yes")
_SIGNUPS = {}
class SignUp(BaseModel):
    username: str = Field(..., pattern=r"^[a-z0-9._-]{3,40}$"); password: str = Field(..., min_length=1, max_length=256)
    full_name: str = Field(..., min_length=2, max_length=80); email: str = Field(..., max_length=120, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    organisation: str = Field("", max_length=80); requested_role: str = Field("viewer", max_length=12)
@router.post("/api/auth/signup")
def signup(b: SignUp, request: Request, response: Response):
    if mode() == "open": raise HTTPException(409, "sign-up is not available in open demo mode")
    if not signup_enabled(): raise HTTPException(403, "self sign-up is switched off; ask an administrator for an account")
    if b.requested_role not in ("viewer", "officer"): raise HTTPException(422, "you can request viewer or officer access; engineer and admin are granted by an administrator")
    ip = request.client.host if request.client else "-"; now = time.time(); hits = [t for t in _SIGNUPS.get(ip, []) if now - t < 3600]
    limit = int(os.environ.get("AQUA_SIGNUP_PER_HOUR", "5") or 5)
    if len(hits) >= limit: raise HTTPException(429, "too many sign-ups from this address; try again later")
    bad = policy(b.password) or ("password must not contain your username" if b.username in b.password.lower() else None)
    if bad: raise HTTPException(422, bad)
    u, email = b.username, b.email.strip().lower(); request.state.audit_detail = f"signup {u[:40]} requested={b.requested_role}"
    with LOCK:
        db = conn()
        if db.execute("SELECT 1 FROM users WHERE username=?", (u,)).fetchone(): raise HTTPException(409, "that username is taken")
        if db.execute("SELECT 1 FROM users WHERE email=?", (email,)).fetchone(): raise HTTPException(409, "that email is already registered")
        db.execute("INSERT INTO users(username,pw,role,active,token_ver,created_at,last_login,email,full_name,org,requested_role) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                   (u, hash_pw(b.password), "viewer", 1, 0, _iso(_now()), _iso(_now()), email, b.full_name.strip(), b.organisation.strip(), b.requested_role)); db.commit()
        tok, exp = make_token(u, 0)
    _SIGNUPS[ip] = hits + [now]; _cookie(response, request, tok); request.state.notion_account = notion_sync.account_id(u)
    return dict(user=u, role="viewer", requested_role=b.requested_role, token=tok, expires=exp, mode=mode(),
                note="Your account is a read-only viewer account." + (" An administrator must approve officer access." if b.requested_role == "officer" else ""))

@router.post("/api/auth/logout")
def logout(response: Response, request: Request):
    if os.environ.get("AQUA_NOTION_ACCOUNT_KEY"):
        who = identity(request) or {}
        request.state.notion_account = notion_sync.account_id(who.get("user"))
    response.delete_cookie(COOKIE, path="/"); return dict(ok=True)

@router.get("/api/auth/me")
def me(request: Request):
    i = identity(request); on = False; name = req = None
    if i and i["via"] != "open":
        r = conn().execute("SELECT totp_on,full_name,requested_role FROM users WHERE username=?", (i["user"],)).fetchone()
        if r: on, name, req = bool(r["totp_on"]), r["full_name"], r["requested_role"]
    return dict(mode=mode(), authenticated=bool(i), user=i and i["user"], role=i and i["role"], mfa=on, full_name=name, requested_role=req if req and i and req != i["role"] else None,
                signup_enabled=signup_enabled() and mode() == "enforced", require_login=require_login() and mode() == "enforced")

class Code(BaseModel):
    code: str = Field(..., max_length=12)
class MfaOff(BaseModel):
    password: str = Field(..., max_length=256); code: str = Field(..., max_length=12)
def _mfa_user(who):
    if who["via"] == "open": raise HTTPException(409, "sign-in is disabled (open demo mode)")
    r = conn().execute("SELECT * FROM users WHERE username=?", (who["user"],)).fetchone()
    if not r: raise HTTPException(404, "no such user")
    return r
@router.post("/api/auth/mfa/setup")
def mfa_setup(request: Request, who=Depends(require("viewer"))):
    with LOCK:
        r = _mfa_user(who)
        if r["totp_on"]: raise HTTPException(409, "two-step sign-in is already on")
        sec = base64.b32encode(secrets.token_bytes(20)).decode().rstrip("="); conn().execute("UPDATE users SET totp=? WHERE username=?", (sec, who["user"])); conn().commit()
    request.state.audit_detail = "mfa setup started"
    return dict(secret=sec, uri=f"otpauth://totp/AQUAFORECAST:{who['user']}?secret={sec}&issuer=AQUAFORECAST&digits=6&period=30", note="Add this to an authenticator app, then confirm with a code to switch it on")
@router.post("/api/auth/mfa/enable")
def mfa_enable(b: Code, request: Request, who=Depends(require("viewer"))):
    with LOCK:
        r = _mfa_user(who)
        if not r["totp"]: raise HTTPException(409, "start setup first")
        step = totp_check(r["totp"], b.code)
        if not step: raise HTTPException(422, "that code is not valid")
        conn().execute("UPDATE users SET totp_on=1, totp_step=? WHERE username=?", (step, who["user"])); conn().commit()
    request.state.audit_detail = "mfa enabled"; return dict(ok=True)
@router.post("/api/auth/mfa/disable")
def mfa_disable(b: MfaOff, request: Request, who=Depends(require("viewer"))):
    with LOCK:
        r = _mfa_user(who)
        if not r["totp_on"]: raise HTTPException(409, "two-step sign-in is not on")
        if not check_pw(b.password, r["pw"]) or not totp_check(r["totp"], b.code, r["totp_step"]): raise HTTPException(401, "password or code is wrong")
        conn().execute("UPDATE users SET totp=NULL, totp_on=0, totp_step=0 WHERE username=?", (who["user"],)); conn().commit()
    request.state.audit_detail = "mfa disabled"; return dict(ok=True)

class Pw(BaseModel):
    old: str = Field(..., max_length=256); new: str = Field(..., max_length=256)
@router.post("/api/auth/password")
def change_password(b: Pw, request: Request, response: Response, who=Depends(require("viewer"))):
    if who["via"] == "open": raise HTTPException(409, "sign-in is disabled (open demo mode)")
    bad = policy(b.new)
    if bad: raise HTTPException(422, bad)
    with LOCK:
        db = conn(); r = db.execute("SELECT * FROM users WHERE username=?", (who["user"],)).fetchone()
        if not r or not check_pw(b.old, r["pw"]): raise HTTPException(401, "current password is wrong")
        db.execute("UPDATE users SET pw=?, token_ver=token_ver+1 WHERE username=?", (hash_pw(b.new), who["user"])); db.commit()
        tok, _ = make_token(who["user"], r["token_ver"] + 1)
    _cookie(response, request, tok); return dict(ok=True, note="all other sessions were signed out")

# ---- user administration (admin) ----
class NewUser(BaseModel):
    username: str = Field(..., pattern=r"^[a-z0-9._-]{3,40}$"); password: str = Field(..., max_length=256); role: str = "viewer"
class UserPatch(BaseModel):
    role: str | None = None; active: bool | None = None; password: str | None = Field(None, max_length=256); reset_mfa: bool | None = None
@router.get("/api/users")
def users(who=Depends(require("admin"))):
    return dict(users=[dict(r) for r in conn().execute("SELECT username,role,active,created_at,last_login,full_name,email,org,requested_role FROM users ORDER BY username")])
@router.post("/api/users")
def add_user(b: NewUser, request: Request, who=Depends(require("admin"))):
    if b.role not in ROLES: raise HTTPException(422, "role must be one of " + ", ".join(ROLES))
    bad = policy(b.password)
    if bad: raise HTTPException(422, bad)
    request.state.audit_detail = f"create {b.username} as {b.role}"
    with LOCK:
        db = conn()
        if db.execute("SELECT 1 FROM users WHERE username=?", (b.username,)).fetchone(): raise HTTPException(409, "that username already exists")
        db.execute("INSERT INTO users(username,pw,role,active,token_ver,created_at) VALUES(?,?,?,?,?,?)", (b.username, hash_pw(b.password), b.role, 1, 0, _iso(_now()))); db.commit()
    return dict(ok=True, username=b.username, role=b.role)
@router.patch("/api/users/{username}")
def patch_user(username: str, b: UserPatch, request: Request, who=Depends(require("admin"))):
    request.state.audit_detail = f"update {username[:40]}: " + ",".join(k for k, v in b.model_dump().items() if v is not None and k != "password") + (",password" if b.password else "")
    with LOCK:
        db = conn(); r = db.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        if not r: raise HTTPException(404, "no such user")
        role = b.role if b.role is not None else r["role"]; active = int(b.active) if b.active is not None else r["active"]
        if role not in ROLES: raise HTTPException(422, "role must be one of " + ", ".join(ROLES))
        if r["role"] == "admin" and (role != "admin" or not active) and db.execute("SELECT COUNT(*) FROM users WHERE role='admin' AND active=1").fetchone()[0] <= 1:
            raise HTTPException(409, "cannot remove or disable the last active admin")
        pw, bump = r["pw"], int(role != r["role"] or active != r["active"])
        if b.password:
            bad = policy(b.password)
            if bad: raise HTTPException(422, bad)
            pw, bump = hash_pw(b.password), 1
        if b.reset_mfa: db.execute("UPDATE users SET totp=NULL, totp_on=0, totp_step=0, token_ver=token_ver+1 WHERE username=?", (username,))   # lost phone: admin resets it
        db.execute("UPDATE users SET role=?, active=?, pw=?, token_ver=token_ver+?, failed=0, locked_until=NULL WHERE username=?", (role, active, pw, bump, username)); db.commit()
    return dict(ok=True)
