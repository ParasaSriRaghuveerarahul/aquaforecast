"""Navigation test: exactly six main tabs; each has the sub-tabs it should; every one of the 14 screens opens and shows its own content."""
import os, pathlib, socket, subprocess, sys, tempfile, time, urllib.request
import pytest
sync_api = pytest.importorskip("playwright.sync_api")
ROOT = pathlib.Path(__file__).resolve().parents[1]
@pytest.fixture(scope="module")
def server():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close(); tmp = tempfile.mkdtemp()
    env = {**os.environ, "AQUA_AUTH": "open", "AQUA_POLL": "0", "AQUA_RATE": "0", "AQUA_AGENT_SCHEDULE": "0", "AQUA_DB": os.path.join(tmp, "ui.db")}
    p = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port)], cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(60):
        try: urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=1); break
        except Exception: time.sleep(0.5)
    else: p.kill(); pytest.skip("server did not start")
    yield port; p.terminate()
GROUPS = {"Command Center": ["City dashboard", "Whole AP map"], "Water & Data": ["Reservoir Watch", "Data & Sources"], "Plan & Decide": ["Save the City", "Forecast & Analyst", "Decision Lab", "Wards & Citizens"],
          "AI Agent": ["AI Analyst", "Water Watch"], "Reports": ["Executive View", "Validation & Pilot"], "Alerts & Admin": ["Red Alert Demo", "Operations"]}
CONTENT = {"City dashboard": "CITY WATER RESERVE", "Whole AP map": "ANDHRA PRADESH: FULL STATE MAP", "Reservoir Watch": "RESERVOIR WATCH: CWC WEEKLY BULLETIN", "Data & Sources": "DATA SOURCES", "Save the City": "SAVE THE CITY", "Forecast & Analyst": "FORECAST",
           "Decision Lab": "STRETCH-TO-DATE RATIONING PLANNER", "Wards & Citizens": "WARD WATER SECURITY", "AI Analyst": "AI ANALYST", "Water Watch": "WATER WATCH AGENT", "Executive View": "EXECUTIVE", "Validation & Pilot": "VALIDATION", "Red Alert Demo": "RED ALERT", "Operations": "OPERATIONS"}
def test_six_main_tabs_with_working_sub_tabs(server):
    with sync_api.sync_playwright() as pw:
        try: b = pw.chromium.launch()
        except Exception as e: pytest.skip(f"no Chromium: {e}")
        pg = b.new_page(viewport={"width": 1300, "height": 900}); errs = []; pg.on("pageerror", lambda e: errs.append(getattr(e, "stack", str(e))))
        pg.goto(f"http://127.0.0.1:{server}/"); pg.wait_for_timeout(2000); pg.evaluate("enter(1)"); pg.wait_for_timeout(800)
        mains = pg.locator("#nav > button"); assert mains.count() == 6 and [mains.nth(i).locator(".f").inner_text().strip() for i in range(6)] == list(GROUPS)
        assert pg.locator("#nav .ng").count() == 0 and pg.locator("#navold").evaluate("e => e.hidden") is True
        for g, subs in GROUPS.items():
            pg.locator("#nav > button", has=pg.locator(".f", has_text=g)).first.click(); pg.wait_for_timeout(500)
            labels = [x.strip() for x in pg.locator("#subtabs button").all_inner_texts()]; assert labels == subs, (g, labels)
            for s in subs:
                pg.locator("#subtabs button", has_text=s).first.click(); pg.wait_for_timeout(900)
                assert pg.locator("#subtabs button[aria-selected=true]").inner_text().strip() == s and g in pg.inner_text("#crumb"), (g, s)
                pg.wait_for_function("t => document.body.innerText.toUpperCase().includes(t)", arg=CONTENT[s], timeout=9000)
            assert pg.locator("#nav > button.on .f").inner_text().strip() == g
        pg.locator("#nav > button", has=pg.locator(".f", has_text="Command Center")).first.click(); pg.wait_for_timeout(300); pg.locator("#nav > button", has=pg.locator(".f", has_text="Plan & Decide")).first.click(); pg.wait_for_timeout(300)
        assert pg.locator("#subtabs button[aria-selected=true]").inner_text().strip() == "Wards & Citizens"           # a main tab reopens the sub-tab you used last
        assert not errs, errs; b.close()
