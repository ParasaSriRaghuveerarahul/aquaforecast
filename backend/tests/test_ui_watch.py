"""Browser test of the Water Watch tab: run the agent, read a proposal, approve one, reject one, read the trace, use the kill switch."""
import os, pathlib, socket, subprocess, sys, tempfile, time, urllib.request
import pytest
sync_api = pytest.importorskip("playwright.sync_api")
ROOT = pathlib.Path(__file__).resolve().parents[1]
@pytest.fixture(scope="module")
def server():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close(); tmp = tempfile.mkdtemp()
    env = {**os.environ, "AQUA_AUTH": "enforced", "AQUA_POLL": "0", "AQUA_RATE": "0", "AQUA_DB": os.path.join(tmp, "ui.db"), "AQUA_ADMIN_PASSWORD": "Admin-pass-123", "AQUA_PBKDF2_ITERS": "2000", "AQUA_AGENT_SCHEDULE": "0"}
    p = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port)], cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(60):
        try: urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=1); break
        except Exception: time.sleep(0.5)
    else: p.kill(); pytest.skip("server did not start")
    yield port; p.terminate()
def test_watch_tab_end_to_end(server):
    with sync_api.sync_playwright() as pw:
        try: b = pw.chromium.launch()
        except Exception as e: pytest.skip(f"no Chromium: {e}")
        pg = b.new_page(viewport={"width": 1300, "height": 1000}); errs = []; pg.on("pageerror", lambda e: errs.append(getattr(e, "stack", str(e))))
        pg.goto(f"http://127.0.0.1:{server}/"); pg.wait_for_timeout(2000); pg.evaluate("enter(14)"); pg.wait_for_selector("text=Sign in to see the agent", timeout=8000)           # not signed in: nothing is shown
        pg.click("#whoami"); pg.fill("#az_u", "admin"); pg.fill("#az_p", "Admin-pass-123"); pg.click("#az_sub"); pg.wait_for_selector("#authov", state="detached", timeout=10000)
        pg.evaluate("enter(14)"); pg.wait_for_selector("text=WATER WATCH AGENT", timeout=8000); pg.click("button:has-text('Run now')"); pg.wait_for_selector("text=proposal(s) waiting for a human decision", timeout=10000)
        pg.wait_for_selector("text=Public advisory: Nellore", timeout=8000); assert "Telugu draft" in pg.inner_text("#wwv") and "not yet validated" in pg.inner_text("#wwv")
        pg.locator("button:has-text('Approve')").first.click(); pg.wait_for_selector("text=executed", timeout=8000)
        pg.locator("button:has-text('Reject')").first.click(); pg.wait_for_selector("text=rejected", timeout=8000)
        pg.click("button:has-text('Trace')"); pg.wait_for_selector("text=Analyst note", timeout=8000); assert "investigate" in pg.inner_text("#wwtrace") and "observe" in pg.inner_text("#wwtrace")
        pg.click("button:has-text('Switch agent OFF')"); pg.wait_for_selector("text=OFF (kill switch)", timeout=8000); pg.click("button:has-text('Run now')"); pg.wait_for_selector("text=switched off", timeout=8000)
        pg.click("button:has-text('Switch agent ON')"); pg.wait_for_selector("text=Agent is now ON", timeout=8000)
        assert not errs, errs; b.close()
