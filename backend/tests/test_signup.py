import time
from tests.test_security import enforced, mk, login, PW, anon, M, auth, TestClient, conn, security
GOOD = dict(username="newuser", password="Valid-pass-77", full_name="Asha Rao", email="asha@example.org", organisation="GVMC", requested_role="viewer")
def _post(c=None, **kw): return (c or TestClient(M.app)).post("/api/auth/signup", json={**GOOD, **kw})
def test_signup_creates_viewer_signs_in_and_can_use_protected_read():
    c = TestClient(M.app); r = _post(c); assert r.status_code == 200, r.text; j = r.json(); assert j["role"] == "viewer" and "aq_session" in r.headers.get("set-cookie", "")
    me = c.get("/api/auth/me").json(); assert me["authenticated"] and me["user"] == "newuser" and me["full_name"] == "Asha Rao" and me["role"] == "viewer"
    assert c.get("/api/users").status_code == 403 and c.post("/api/cities/vsk/actions", json=dict(title="x y z", lead_days=3), headers={"X-Requested-With": "AQUAFORECAST"}).status_code == 403
    assert login("newuser", "Valid-pass-77")[1].status_code == 200
def test_officer_request_is_pending_until_admin_approves():
    c = TestClient(M.app); r = _post(c, username="wantsofficer", email="w@example.org", requested_role="officer"); assert r.json()["role"] == "viewer" and "administrator must approve" in r.json()["note"]
    assert c.get("/api/auth/me").json()["requested_role"] == "officer"
    a, _ = login("admin1"); h = {"X-Requested-With": "AQUAFORECAST"}; row = next(u for u in a.get("/api/users").json()["users"] if u["username"] == "wantsofficer"); assert row["requested_role"] == "officer" and row["email"] == "w@example.org"
    assert a.patch("/api/users/wantsofficer", json={"role": "officer"}, headers=h).status_code == 200 and login("wantsofficer", "Valid-pass-77")[0].get("/api/auth/me").json()["role"] == "officer"
def test_signup_validation_and_duplicates():
    assert _post(requested_role="admin").status_code == 422 and _post(requested_role="engineer").status_code == 422
    for bad in ("short1", "alllettersnodigit", "Contains-newuser-1x", "aaaaaaaaaa1"): assert _post(password=bad).status_code == 422, bad
    assert _post(email="not-an-email").status_code == 422 and _post(username="Bad Name!").status_code == 422 and _post(full_name="x").status_code == 422
    assert _post().status_code == 200 and _post(email="other@example.org").status_code == 409 and _post(username="other1").status_code == 409
    r = _post(username="view1", email="v1@example.org"); assert r.status_code == 409
def test_signup_limits_switch_and_open_mode(monkeypatch):
    monkeypatch.setenv("AQUA_SIGNUP_PER_HOUR", "2"); auth._SIGNUPS.clear()
    codes = [_post(username=f"user{i}x", email=f"u{i}@example.org").status_code for i in range(3)]; assert codes == [200, 200, 429]
    monkeypatch.setenv("AQUA_SIGNUP", "0"); assert _post(username="blocked1", email="b@example.org").status_code == 403 and anon.get("/api/auth/me").json()["signup_enabled"] is False
    monkeypatch.setenv("AQUA_SIGNUP", "1"); monkeypatch.setenv("AQUA_AUTH", "open"); assert _post(username="demo123", email="d@example.org").status_code == 409
    auth._SIGNUPS.clear()
def test_optional_login_gate_keeps_public_pages_open(monkeypatch):
    assert anon.get("/api/cities").status_code == 200
    monkeypatch.setenv("AQUA_REQUIRE_LOGIN", "1"); g = TestClient(M.app)
    assert g.get("/api/cities").status_code == 401 and g.get("/api/public/advisory").status_code == 200 and g.get("/api/auth/me").json()["require_login"] is True and g.get("/healthz").status_code == 200
    c, r = login("view1"); assert r.status_code == 200 and c.get("/api/cities").status_code == 200
    assert TestClient(M.app).post("/api/auth/signup", json={**GOOD, "username": "gated01", "email": "g@example.org"}).status_code == 200      # signing up must work while gated
