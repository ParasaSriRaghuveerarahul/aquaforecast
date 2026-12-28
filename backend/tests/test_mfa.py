import time
from tests.test_security import enforced, login, auth, M, TestClient, PW          # reuse the enforced-mode fixture and helpers
def _on(u="off1"):
    c, r = login(u); assert r.status_code == 200; h = {"X-Requested-With": "AQUAFORECAST"}
    sec = c.post("/api/auth/mfa/setup", headers=h).json()["secret"]; assert c.post("/api/auth/mfa/enable", json={"code": auth.totp_code(sec)}, headers=h).status_code == 200
    return c, sec, h
def test_totp_matches_rfc6238_vector():
    import base64; sec = base64.b32encode(b"12345678901234567890").decode()        # RFC 6238 test key
    assert auth.totp_code(sec, 59 // 30, digits=8) == "94287082"
def test_login_needs_code_once_on():
    _, sec, _ = _on()
    assert login("off1")[1].status_code == 401 and "one-time" in login("off1")[1].json()["detail"]
    c = TestClient(M.app); assert c.post("/api/auth/login", json={"username": "off1", "password": PW, "otp": "000000"}).status_code == 401
    step = int(__import__("time").time() // 30)
    ok = TestClient(M.app).post("/api/auth/login", json={"username": "off1", "password": PW, "otp": auth.totp_code(sec, step + 1)}); assert ok.status_code == 200
    assert TestClient(M.app).post("/api/auth/login", json={"username": "off1", "password": PW, "otp": auth.totp_code(sec, step + 1)}).status_code == 401   # replay refused
def test_wrong_enable_code_and_disable_and_reset():
    c, r = login("off1"); h = {"X-Requested-With": "AQUAFORECAST"}; c.post("/api/auth/mfa/setup", headers=h)
    assert c.post("/api/auth/mfa/enable", json={"code": "111111"}, headers=h).status_code == 422
    assert login("off1")[1].status_code == 200                                      # not on yet: password alone still works
    c2, sec, h2 = _on("eng1"); assert c2.get("/api/auth/me").json()["mfa"] is True
    assert c2.post("/api/auth/mfa/disable", json={"password": "bad", "code": "000000"}, headers=h2).status_code == 401
    a = login("admin1")[0]; assert a.patch("/api/users/eng1", json={"reset_mfa": True}, headers=h2).status_code == 200
    assert login("eng1")[1].status_code == 200
def test_mfa_unavailable_in_open_mode(monkeypatch):
    monkeypatch.setenv("AQUA_AUTH", "open"); assert TestClient(M.app).post("/api/auth/mfa/setup").status_code == 409
