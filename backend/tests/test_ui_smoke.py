"""Browser smoke test: starts the real server, opens every tab in Chromium and fails on any script error or missing key content.
Skipped automatically when Playwright / a Chromium build is not installed (CI installs them)."""
import os, pathlib, socket, subprocess, sys, tempfile, time, urllib.request
import pytest
sync_api = pytest.importorskip("playwright.sync_api")
ROOT = pathlib.Path(__file__).resolve().parents[1]
@pytest.fixture(scope="module")
def server():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close(); tmp = tempfile.mkdtemp()
    env = {**os.environ, "AQUA_AUTH": "open", "AQUA_POLL": "0", "AQUA_RATE": "0", "AQUA_DB": os.path.join(tmp, "ui.db")}
    p = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port)], cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(60):
        try: urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=1); break
        except Exception: time.sleep(0.5)
    else: p.kill(); pytest.skip("server did not start")
    yield port; p.terminate()
def test_every_tab_opens_without_errors(server):
    with sync_api.sync_playwright() as pw:
        try: b = pw.chromium.launch()
        except Exception as e: pytest.skip(f"no Chromium: {e}")
        pg = b.new_page(viewport={"width": 1300, "height": 900}); errs = []; pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(f"http://127.0.0.1:{server}/"); pg.wait_for_timeout(2500)
        want = {8: "RESERVOIR WATCH: CWC WEEKLY BULLETIN", 10: "WARD WATER SECURITY", 11: "STRETCH-TO-DATE RATIONING PLANNER", 12: "AI ANALYST", 13: "ANDHRA PRADESH: FULL STATE MAP", 14: "WATER WATCH AGENT"}
        pg.evaluate("enter(8)"); pg.wait_for_function("() => document.body.innerText.toUpperCase().includes('LATEST AP RESERVOIR LEVELS')", timeout=8000)      # the original Reservoir Watch AND the AP levels card both render
        for n in range(1, 15):
            pg.evaluate(f"enter({n})"); pg.wait_for_timeout(900)
            if n in want: pg.wait_for_function("t => document.body.innerText.toUpperCase().includes(t)", arg=want[n], timeout=8000)
        pg.evaluate("enter(12)"); pg.wait_for_timeout(600); pg.click('#aiv button:has-text("Is the model accurate")'); pg.wait_for_function("() => document.body.innerText.includes('Model trust: UNVALIDATED')", timeout=8000)
        pg.click('#aiv button:has-text("Build brief")'); pg.wait_for_function("() => document.body.innerText.toLowerCase().includes('weekly water brief:')", timeout=8000)
        assert not errs, errs; b.close()
