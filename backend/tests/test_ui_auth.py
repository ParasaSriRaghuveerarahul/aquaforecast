"""Browser test of the real sign-up / sign-in flow with the login gate switched on (skipped without Playwright/Chromium)."""
import os, pathlib, socket, subprocess, sys, tempfile, time, urllib.request
import pytest
sync_api = pytest.importorskip("playwright.sync_api")
ROOT = pathlib.Path(__file__).resolve().parents[1]
@pytest.fixture(scope="module")
def server():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close(); tmp = tempfile.mkdtemp()
    env = {**os.environ, "AQUA_AUTH": "enforced", "AQUA_REQUIRE_LOGIN": "1", "AQUA_POLL": "0", "AQUA_RATE": "0", "AQUA_DB": os.path.join(tmp, "ui.db"), "AQUA_ADMIN_PASSWORD": "Admin-pass-123", "AQUA_PBKDF2_ITERS": "2000"}
    p = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port)], cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(60):
        try: urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=1); break
        except Exception: time.sleep(0.5)
    else: p.kill(); pytest.skip("server did not start")
    yield port; p.terminate()
def test_gate_signup_signin_and_admin_approval(server):
    with sync_api.sync_playwright() as pw:
        try: b = pw.chromium.launch()
        except Exception as e: pytest.skip(f"no Chromium: {e}")
        pg = b.new_page(viewport={"width": 1300, "height": 900}); errs = []; pg.on("pageerror", lambda e: errs.append(getattr(e, "stack", str(e))))
        pg.goto(f"http://127.0.0.1:{server}/"); pg.wait_for_selector("#authov", timeout=10000)                                   # the gate blocks the app until sign-in
        pg.click("#az_tabup"); pg.fill("#az_n", "Asha Rao"); pg.fill("#az_e", "asha@example.org"); pg.fill("#az_org", "GVMC"); pg.fill("#az_su", "asha01"); pg.fill("#az_sp", "Valid-pass-77"); pg.fill("#az_sq", "Different-pass-1")
        pg.select_option("#az_sr", "officer"); pg.check("#az_sc"); pg.click("#az_sub"); pg.wait_for_function("() => document.getElementById('authmsg').textContent.includes('do not match')")
        pg.fill("#az_sq", "Valid-pass-77"); pg.click("#az_sub"); pg.wait_for_selector("#authov", state="detached", timeout=10000)
        pg.wait_for_function("() => document.getElementById('whoami').textContent.includes('asha01')", timeout=8000)
        assert "(viewer)" in pg.inner_text("#whoami")                                                                          # officer access is only requested, not granted
        pg.evaluate("enter(9)"); pg.wait_for_selector("text=SIGNED IN", timeout=8000); pg.click("#lout"); pg.wait_for_selector("#authov", timeout=8000)
        pg.fill("#az_u", "admin"); pg.fill("#az_p", "Wrong-pass-1"); pg.click("#az_sub"); pg.wait_for_function("() => document.getElementById('authmsg').textContent.includes('wrong username or password')")
        pg.fill("#az_p", "Admin-pass-123"); pg.click("#az_sub"); pg.wait_for_selector("#authov", state="detached", timeout=10000)
        pg.evaluate("enter(9)"); pg.wait_for_selector("text=Approve officer", timeout=10000); pg.click("button:has-text('Approve officer')")
        pg.wait_for_selector("text=asha@example.org", timeout=8000); pg.wait_for_selector("text=HEALTHY", timeout=10000)          # the database card reports a healthy database
        assert not errs, errs; b.close()
