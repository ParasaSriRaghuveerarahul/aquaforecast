# AQUAFORECAST (engineering upgrade, phase 1)
Run: `cd backend && pip install fastapi uvicorn pydantic numpy httpx pytest && uvicorn app.main:app --reload` then open http://localhost:8000/docs. Tests: `pytest`.
Full stack: `cp .env.example .env && docker compose up` (PostGIS loads database/schema.sql).
Run everything on one port: uvicorn app.main:app (from backend/) then open http://localhost:8000 . The page serves your original UI; the Backend badge turns green and checks the Python engine against the browser engine.

## v9.6 (six main tabs, agent workflow guide)
- **Navigation**: the 14 screens are grouped into **6 main tabs with sub-tabs** (Command Center: City dashboard, Whole AP map; Water & Data: Reservoir Watch, Data & Sources; Plan & Decide: Save the City, Forecast & Analyst, Decision Lab, Wards & Citizens; AI Agent: AI Analyst, Water Watch; Reports: Executive View, Validation & Pilot; Alerts & Admin: Red Alert Demo, Operations). A main tab reopens the sub-tab you used last. On phones all six fit in the bottom bar.
- **Bug fixed**: v9.5 accidentally replaced the original Reservoir Watch renderer with the Water Watch one (same function name), so the CWC bulletin table did not show. The browser tests now check it.
- **docs/AGENT_WORKFLOW.md** and a "How this agent works" panel in the Water Watch tab explain the loop, the rules, the human step, the checks and an example timeline.

## v9.5 (sign-up, login gate, database check, Water Watch agent)
- **Sign-up and sign-in**: a modal opened from the header ("Sign in") or automatically when `AQUA_REQUIRE_LOGIN=1`. Create account (`POST /api/auth/signup`): full name, email, organisation, username, password (10+ characters, letters and digits). New accounts are **viewers**; asking for **officer** access leaves the account a viewer until an administrator approves it on Operations (an "Approve officer" button appears). Engineer and admin are only ever granted by an administrator. Limits: 5 sign-ups per hour per address (`AQUA_SIGNUP_PER_HOUR`); `AQUA_SIGNUP=0` switches self sign-up off. Not available in open demo mode. **No email verification yet** (no mail server is wired in), so treat sign-up as "request an account".
- **Login gate** (`AQUA_REQUIRE_LOGIN=1`, with `AQUA_AUTH=enforced`): every `/api` call except sign-in, sign-up, `/api/public/*`, CAP and health needs a session; the page shows the sign-in modal first.
- **Database check** (`GET /api/db/status`, Operations card): engine, journal mode, schema version against the latest, every table with its row count, integrity check and a real write test that is rolled back. All feature tables are now created by migrations 4 to 6 at start (previously some were created on first use), so a fresh or upgraded database is complete before any request. **The database is SQLite**; PostgreSQL is prepared (`database/schema.sql`) but not wired in.
- **Water Watch agent** (`backend/app/watch.py`, new tab): observe all cities, investigate with the AI Analyst's read-only tools, decide by fixed rules, **propose** actions (public advisory in English and a Telugu draft, staff alert, action to start, data refresh, weekly brief). A staff member approves or rejects; only an approval runs one of five allow-listed actions (publish to the public notice board, send the staff alert, add to the action tracker, note a data task, file a brief). Every run keeps a full trace; a kill switch (admin) stops runs; predictions are logged and later checked against real readings (scoreboard). The only thing it does by itself is one short nudge to staff recipients when a HIGH RISK or CRITICAL case is waiting (at most once per 2 hours; `AQUA_AGENT_NOTIFY=0` turns it off). With `ANTHROPIC_API_KEY` an AI model also writes the short analyst note; it never creates or approves proposals. Settings: `AQUA_AGENT_SCHEDULE` (1/0), `AQUA_AGENT_HOURS` (6), `AQUA_AGENT_MAX_PROPOSALS` (12), `AQUA_AGENT_EXPIRE_DAYS` (5), `AQUA_AGENT_STALE_DAYS` (10), `AQUA_AGENT_CHECK_DAYS` (14), `AQUA_NOTICE_DAYS` (7).
- **One starting level everywhere**: when a real reservoir reading exists for a city, the agent, wards, stress board, deadlines, sensitivity and index all start the "latest level" case from it.
- Fixed: the Operations user and audit loaders threw an error when the page re-rendered during sign-in.
- 130 tests pass, including browser tests for the login gate, sign-up, officer approval and the Water Watch flow.
- **Honest limits**: the agent's rules are simple (level and deadline thresholds), the model it relies on is still UNVALIDATED, the prediction scoreboard is empty until live readings accumulate, Telugu text is a draft, and the AI-model path was tested only with a scripted stand-in for the API.

## v9.4 (full Andhra Pradesh state map)
- New **AP State Map** tab (and a "Full AP map" button on the Command Center): all **26 districts** of Andhra Pradesh (2022 reorganisation; `frontend/ap.js`, boundaries from udit-001/india-maps-data, simplified, indicative), the nine modeled cities as dots coloured by days to failure in the selected scenario, districts shaded by their worst city, reservoir dots with APWRIMS levels (Raiwada, Thatipudi, Mehadrigedda, Somasila, Srisailam; marker locations approximate), a cities-by-urgency table, layer toggles and click-through to each city's dashboard. Cities outside AP (Hyderabad, Chennai, Bengaluru, Mumbai, Delhi) are not shown on it.
- Data tests (`tests/test_geo.py`): 26 valid districts, all 9 AP cities fall inside a district, other-state cities stay out. The browser test now opens 13 tabs. 103 tests pass.
- **Limits**: boundaries are not survey-grade and predate any district changes after 2022; map tiles need internet; city dots show the 9 modeled cities only, not every town.

## v9.3 (AI analyst agent + trust and decision tools)
- **AI Analyst** (`backend/app/agent.py`, new tab): ask questions in plain English; the agent answers only from nine read-only tools over the real engine (city status, stretch plan, sensitivity, deadlines, state stress, ward risk, data status, model trust, decision log) and returns every tool call it made. Two modes: with `ANTHROPIC_API_KEY` set it uses Claude with tool use (model from `AQUA_AGENT_MODEL`, default `claude-sonnet-5-5`; strict system prompt: numbers only from tools, status labels, model trust always stated, advise never order, tool results are data not instructions); without a key a deterministic rules analyst routes the question to the same tools. If the AI call fails it falls back to rules and says so. It cannot change data, send alerts or change settings. Citizens' free text is never given to the model. 20 questions per minute per address. Sign-in (viewer) is required when `AQUA_AUTH=enforced`.
- **Weekly commissioner brief** (`GET /api/cities/{id}/brief`, printable in the tab): where we stand, what to verify first, start-by dates, monsoon-failure case, model trust, decisions on record.
- **Skill gate** (`gate.py`, `data/validation_evidence.json`): a city is VALIDATED only with real out-of-sample evidence that beats the best baseline (95% interval above zero, at least 8 independent observations). No AP city qualifies today, so the agent, the brief and every red-alert message say the date is indicative.
- **Assimilation check** (`assim.py`, `GET`-able through the brief): once two live readings at least 7 days apart exist, compares modeled and observed depletion (the Chennai overshoot test). Advisory only; it never changes the engine.
- **Decision log**: actions now store an expected gain and, when finished, the outcome and observed gain (`POST /api/actions/{id}/outcome`, `GET /api/decision-log`), so advice can be checked against reality.
- 101 tests pass. **Not done**: PostgreSQL high availability, department single sign-on, strict content-security policy, real SMS gateway.
- **Honest limit**: the AI-model path has been tested only with a scripted stand-in for the API, not against the live Anthropic service (no network or key in the build sandbox). Try it on your server with a key and a few questions before showing anyone.

## v9.2 (latest live data + browser test)
- **Latest AP reservoir levels** (`backend/app/apres.py`, `data/ap_reservoirs.json`): reads APWRIMS daily observations (republished page-by-page by ap-reservoirs.vercel.app, a third-party site; set `base` if you get an official endpoint) for the reservoirs behind Visakhapatnam (Raiwada + Thatipudi + Mehadrigedda), Nellore (Somasila), Vijayawada (Prakasam Barrage), Tirupati (Kalyani Dam) and Anantapur (Mid Pennar + Penna Ahobilam). Re-reads every 3 hours (`AP_RES_CHECK_HOURS`), writes one combined level per city to `reservoir_observations` (so the engine, alerts and screens agree), and updates a city only when **all** its reservoirs were read and passed plausibility checks. Failures are logged in Data & Sources, never hidden.
- **Bundled real snapshot of 28 Nov 2026**: Visakhapatnam 93.7% (7.59 of 8.10 TMC; it was 28.5% mid-2026), Nellore proxy Somasila 25.4%. A live sync overwrites it. The Reservoir Watch tab has a new "Latest AP reservoir levels" card with national and southern CWC context (bulletin of 26 Nov 2026: India 60.19% full, southern region 37.52%; reported by Down To Earth, a secondary source).
- **Honest limit**: the live reader could not be tried against the real website from the build sandbox (network blocked). It is tested against a page layout copied from the site; if the layout changes it fails loudly (`could not read capacity / latest observation`). Cities not listed keep an estimated pool.
- **Browser smoke test** (`tests/test_ui_smoke.py`, Playwright): opens all 11 tabs of the real server and fails on any script error. 92 tests pass.

## v9.1 (real maps)
- City maps (Command Center and Save the City) now use Leaflet (`frontend/vendor/`) with live OpenStreetMap tiles, drag/zoom, and real administrative boundaries from `frontend/geo.js`: AP districts, LGD mandal boundaries and Vijayawada's DataMeet ward boundaries. Zones and reservoirs sit at their real coordinates and are coloured by the simulation; click a zone to open its dashboard.
- Boundary sources: LGD sub-districts via ramSeraph/indian_admin_boundaries, AP districts via udit-001/india-maps-data, Vijayawada wards via DataMeet Municipal_Spatial_Data. Simplified for display and not legal boundaries; replace with official municipal ward data when available.
- Zone areas inside a city are shown as points, supply links are schematic, and the Reservoir Watch state tile map is unchanged.

## v9.0 (complete UI/UX redesign, no engine or API changes)
- New "Deep Ocean Mission Control" design system in `frontend/ui.css` (layered over the existing functional CSS) with self-hosted Manrope + Bricolage Grotesque fonts in `frontend/fonts/` (CSP-safe, no external requests).
- Sidebar navigation with icons and groups (Monitor, Decide, Report, Admin), glass top bar with live status, breadcrumb and command palette button; icon rail on tablets, bottom tab bar on phones.
- Cinematic landing page with animated water canvas; glass cards, gradient KPIs, area-gradient charts, glowing map zones with a dark map-tile filter, refined drawer, toasts, demo bar and forms.
- `sim()` and all API calls are untouched, so the browser-vs-Python parity test still applies.

## v8.3 (readiness items from the checklist)
- **Two-step sign-in (TOTP)**: optional per user (`/api/auth/mfa/setup`, `/enable`, `/disable`); works with any authenticator app; a used code cannot be replayed; an admin can reset a lost phone (`PATCH /api/users/{name}` with `reset_mfa`). The sign-in form has a one-time-code field and Operations has a setup card.
- **Browser-vs-Python engine parity test** (`backend/tests/test_frontend_parity.py`, needs Node): 189 city/scenario/lever cases must match.
- **Citizen-report retention**: reports are deleted after 30 days.
- **Accessibility**: names and live regions for the new tabs' controls.
- 88 tests pass.

## v8.2 (new "Decision Lab" tab: tools not offered by the public AP water portals we reviewed)
1. **Stretch-to-date rationing planner** (`/api/cities/{id}/stretch`): smallest uniform demand cut that makes water last N days, with gross lpcd before/after and the cut-vs-days curve.
2. **Verify-first sensitivity** (`/api/cities/{id}/sensitivity`): moves each input by 10%, ranks by days of swing, and names the biggest-swing input that is not yet OFFICIAL data.
3. **State stress board** (`/api/stress`): one rainfall + demand shock applied to all cities; first to fail, cities failing within 60 days, statewide shortfall.
4. **Decision-deadline matrix** (`/api/deadlines`): per city, the latest start date of each remedy (today + days to failure - lead time), with LATE flags.
5. **Forecast receipts ledger** (`POST /api/ledger/snapshot` officer, `GET /api/ledger`): hash-chained record of every prediction; reports chain validity and forecast STABILITY (not accuracy).
All outputs are MODELED; lead times and benchmarks are assumptions. 82 tests pass.

## v8.1 (new "Wards & Citizens" tab, 5 additions)
1. **Ward water security + tanker planner** (`/api/cities/{id}/wards`, `/tankers`): safe days per ward, and a priority allocation of a tanker fleet. The ward split is ILLUSTRATIVE until a utility supplies ward-wise data. Tankers are planned only once the modeled reserve reaches the failure floor.
2. **Citizen reports with hotspot detection** (`POST /api/public/report`, `GET /api/cities/{id}/reports`): five report types, no personal data, 5 reports/hour per device, hotspot = 3+ same-kind reports from one ward in 24 h. Reports are unverified and lower that ward's safe days slightly.
3. **Water Security Index** (`/api/wsi`): transparent 0-100 score and ranking of all cities (runway 40%, supply/demand 25%, storage above floor 20%, official-data share 15%).
4. **Action tracker** (`/api/cities/{id}/actions`, `/api/actions/{id}/status`, officer role): each action stores its lead time; latest start = today + days to failure - lead time; items still "todo" past that point are flagged LATE. Changes go to the audit log.
5. **Ward advisory** (`/api/public/ward-advisory`): ready-to-send English and Telugu text per ward (the Telugu is a draft needing native review).

## v8.0 (government-readiness hardening)

**Run it (local demo, sign-in off):** `./run_demo.sh` (Windows: `run_demo.bat`). The header shows "Open demo mode".
**Run it (production-style, sign-in on):** `AQUA_ADMIN_PASSWORD='ChangeMe-12345' uvicorn app.main:app` (from `backend/`). Sign in on the **Operations** tab. If you set no password, a random one is printed once in the server log.

What is new
- **Sign-in and roles** (viewer < officer < engineer < admin). PBKDF2 passwords, HttpOnly SameSite cookie sessions (or Bearer tokens for API clients), 5-failure lockout, CSRF header check, immediate effect of role changes/disabling. Every write endpoint is protected: level upload (engineer), sync / feed checks / diagnostics / demo alert / incidents (officer), users / audit / backups / alert test (admin).
- **Tamper-evident audit log** (hash-chained; "Verify integrity" button) of every change and every refused request.
- **Security layer:** rate limits (per IP), request-size cap, security headers + Content-Security-Policy, escaped server text in the UI (XSS), no external font dependency, `/api/v1/...` alias, JSON logs, request IDs.
- **Incident register for red alerts:** a city turning CRITICAL opens an incident; officers acknowledge / resolve it; if nobody acknowledges within `ALERT_ESCALATE_MIN` minutes ONE escalation message is sent; recovered cities auto-resolve.
- **Public bilingual advisory page** `/advisory.html` (English / తెలుగు), accessible, no sign-in. **CAP 1.2 alert files** at `/api/cap/active` and `/api/cap/<city>.xml` (status "Test" until a department adopts the rules).
- **Open data:** `/api/export/cities.csv`, `/api/export/cwc.csv`. **Ops:** `/healthz`, `/readyz`, `/metrics` (Prometheus), daily database backups (14 kept) + "Back up now", versioned schema migrations, SQLite WAL mode.
- **Accessibility and compliance pages** `/legal.html` (accessibility statement, privacy, terms, contact: the department must fill the highlighted fields). Skip link, focus outlines, `<main>` landmark.
- **Quality:** 19 new security/incident/CAP tests, the date-dependent government-feed test is fixed, GitHub Actions CI (lint, tests, dependency scan, script syntax).
- Docs: `SECURITY.md`, `docs/GOVERNANCE.md` (roles, alert SOP, data dictionary), `docs/RUNBOOK.md`, `docs/GOVT_READINESS.md` (what is done vs still required).

Still NOT done (see `docs/GOVT_READINESS.md`): real utility/SCADA data feeds, calibration on real history and independent validation, PostgreSQL/high availability, a CERT-In-empanelled security audit, full Telugu translation of the staff dashboard, ward-level and tanker modules. Do not present this as a certified or official system.

## What is real
- FastAPI + Pydantic: /api/cities, /water-status, /forecast, /rainfall, POST /api/simulation, POST /api/optimization, /api/data-health.
- Engine (backend/app/engine.py): water balance, 7 scenarios, counterfactual attribution, Monte Carlo, constrained optimizer. Unit-tested.
- Open-Meteo connector (rainfall forecast) with validation and ingestion logging.
- Every metric carries a provenance status (OFFICIAL reported / ESTIMATED / MODELED / SIMULATED).
## Not built yet (honest list)
Next.js + MapLibre frontend wired to the API; PostGIS runtime (API currently uses SQLite for logs; schema.sql is the Postgres target); India-WRIS / CGWB / IMD connectors (no verified open API wired, shown as UNAVAILABLE); historical data and ML forecast comparison (needs real history); auth, reports, alerts, model-health page.
Reference values come from public reports cited per city in data/cities.json; demand and supply are estimates.

## Live data (v2)
- Scheduler: backend polls Open-Meteo forecast for every city every 20 minutes (AQUA_POLL_SECONDS, default 1200) and refreshes 5 years of daily rainfall history (ERA5 reanalysis) once a day. AQUA_POLL=0 disables it.
- /api/data-health: per-dataset status (CONNECTED / DEGRADED / STALE / FAILED / NO SYNC YET), valid and rejected record counts, last success age, last error, plus what is reported-only and what is unavailable.
- /api/cities/{id}/rain-signal: observed 30-day rainfall vs the 5-year normal for the same window. LOW confidence flag in dry seasons. The UI can apply it to the simulation (manual button or auto-apply).
- UI: header shows true sync state (LIVE / OFFLINE); Data Health card; click any KPI to trace metric -> calculation -> inputs -> source/status/date.
- Validation tab: leave-one-report-out check added to the Mumbai backtest.
- Not verified in the build sandbox: live calls to open-meteo.com (network blocked there). Ingestion is unit-tested with mocked responses; run it on your machine to confirm.

## v3
- Validation: out-of-sample Chennai backtest (Dec 2025 to Jul 2026, 3 reports, dates approximate). Uncalibrated model overshoots depletion (48.9 pts); Mumbai's fitted term does not transfer (73.6 pts); one Chennai term fits 2.1 pts in-sample, 4.5 pts leave-one-out. Horizons are stress horizons until calibrated per utility.
- Executive tab: "Generate municipal report" builds a printable 9-section report (Print / Save as PDF) from current model state.
- Reservoir CSV upload (POST /api/reservoir-levels, header city,reservoir,date,storage_pct): validated, logged, shown in Data Health (stale after 3 days), applicable to the simulation with its as-of date.
- Tests: 11 backend tests. Live calls to open-meteo.com are not verified in the build sandbox.

## v4 (voice demo and responsive pass)
- Responsive: phone, tablet and desktop layouts; map zoom buttons and touch-friendly charts; smaller label set on phones; wide charts and tables scroll inside their cards; demo bar wraps on small screens.
- Not verified in the build sandbox: how it looks on real devices (no browser available there), and voice quality (tested with a mocked speech engine).


## v4.2 (shorter, faster, natural voice; Data & Sources page)
- Voice choice now ranks natural/neural voices first (for example Microsoft "Natural" voices in Edge), then Google voices, then the rest. Natural tone depends on the voices installed on the device.
- New tab "Data & Sources" (key 6, or open the page with #data): every source, what it is used for, whether it is live, reported, estimated or not connected, and the date its data runs up to. With the backend running it also shows the true sync health (records, last success, last error).
- Mumbai level updated to 95.84% (BMC, 3 Oct 2026).

Government reservoir feeds (all 8 cities): fully current readings are held by the utilities and water departments, which release them about once a month and do not expose live systems to the public. So `backend/app/govt.py` checks each city's feed on every poll cycle (default 20 minutes) and ingests ONLY when the content changed (SHA-256 of the file/response). Between releases the numbers do not change; a new release is validated, stored with its as-of date and picked up on the next cycle, and the UI applies it automatically within about a minute (toast: "New government data for ...").
- Configure per city in `data/govt_sources.json` (authority, `cadence_days`, feed `url` and optional `auth_env`), or drop a CSV at `data/govt_drop/<city>.csv` (header `reservoir,date,storage_pct`; an `ALL` row = total system storage). No department endpoint is wired yet: every city shows NOT CONFIGURED until you provide a file or URL.
- API: `GET /api/govt-feed` (authority, cadence, data as of, next release expected, last checked, last changed, status), `POST /api/govt-feed/check`. Also listed in `/api/data-health`. 15 backend tests pass.
- Public figures can lag the departments' own records; the Data & Sources tab says so next to the per-city table.

Not verified here: real microphone recording, the neural-clip script (needs internet and a service I cannot reach), and how any voice sounds.


## v5
- The second-language narration, its audio files and tooling are removed. The guided demo is English only.
- Data & Sources table: every live-capable source shows LIVE only when it has really synced (from /api/data-health), otherwise OFFLINE, STALE, FAILED, DEGRADED or NO SYNC YET. "Data available up to" comes from the newest record in the database. Ten live-capable rows: backend scheduler, Python engine parity check, Open-Meteo forecast rainfall, forecast temperature + evapotranspiration, historical rainfall, historical temperature + evapotranspiration, Open-Meteo Flood API river discharge, NASA POWER rainfall (independent cross-check), government feed watcher, OpenStreetMap tiles.
- New real keyless sources (all validated and logged; failures are shown, never hidden): Open-Meteo temperature and ET0, Open-Meteo Flood API (GloFAS river discharge), NASA POWER rainfall. Endpoint: GET /api/cities/{id}/signals (temperature, ET0, river discharge vs 30-day mean, 30-day rainfall agreement between two independent sources).
- New page "Red Alert Demo": what a red alert looks like, with GENERIC numbers clearly labelled. No other page uses generic numbers.
- Not verified in the build sandbox: live calls to open-meteo.com, flood-api.open-meteo.com and power.larc.nasa.gov (network blocked there). Ingestion is unit-tested with mocked responses; confirm on your machine that each row turns LIVE.
- Red Alert Demo (v5.1): type your own experimental readings (reserve %, demand, supply) and watch the alert level, countdown, zones and commissioner message react. Includes an alert log, escalation ladder with a demo Acknowledge button, and preset levels. Rule shown on the page: days to failure = (reserve - 15%) x 30,000 ML pool / daily deficit; level thresholds are the same as the live app (60 / 30 / 14 days). All numbers on that page are GENERIC.

## Red-alert SMS / WhatsApp (only the CRITICAL level sends)
Red = projected supply-demand failure in under 14 days (the same rule that colours the Alert Center red). Watch, high-risk and normal never send.
**Recipients:** `ALERT_PHONES=9876500001,9876500002,9876500003` (10-digit Indian mobiles are normalised to +91). **Provider:** `ALERT_PROVIDER` = `log` (default dry run, nothing leaves the server) | `ntfy` (free phone push; set `NTFY_TOPIC`) | `webhook` (any HTTP service such as MSG91, Fast2SMS or n8n; it receives JSON `{to, message, source}`).
**Go live:** set `NTFY_TOPIC` (with `ALERT_PROVIDER=ntfy`) and subscribe your phone to that topic in the free ntfy app; on Render add them as environment variables (they are declared in `render.yaml` with `sync: false`, so no secret is stored in the repo). Then open *Red Alert Demo* and press **Send a TEST message**; it is clearly labelled as a test and limited to 5 per hour.
**Behaviour:** one message when a city enters red; repeated at most every `ALERT_REPEAT_HOURS` (24) while it stays red; a number that failed is retried on later cycles (max 6) without re-sending to the others; every attempt is logged with numbers masked (`GET /api/alerts/status`).
**Real-world notes:** Indian SMS needs DLT registration with your provider; A free Render instance sleeps without traffic and has a temporary disk, so use an uptime pinger (or a paid instance) if you need alerts to be reliable; after a restart a city that is still red can be alerted once more.
Never commit `.env` (it is git-ignored and docker-ignored).

## v5.2 (Open-Meteo 429 fix)
- Forecast calls to api.open-meteo.com were rejected with HTTP 429 on shared hosts (Render). `_get` now sends a User-Agent, spaces Open-Meteo calls ~0.6 s apart and retries 429/5xx (honouring Retry-After). Each poll cycle makes ONE multi-location request per forecast dataset instead of 16 single-city requests. Per-city error reporting is unchanged: if Open-Meteo still refuses, the Data Health row shows the real error.

## v5.3 (full audit)
- Alerts: `ALERT_PROVIDER` values are trimmed and an empty or mixed-case provider no longer breaks sending (empty = dry-run `log`). Phone numbers with spaces (`+91 98765 00001`) are accepted.
- Poll loop: alerts run first and each step (alerts, government feed, data poll) is isolated, so a crash or slow data poll can never stop alert checks.
- Open-Meteo: after a final HTTP 429 the host is skipped for 5 minutes instead of being hit ~150 times per cycle; `/api/weather` now uses the same User-Agent/throttle and caches each location for 10 minutes.

## v5.4
- Poll interval is now 20 minutes (`AQUA_POLL_SECONDS=1200`, in `render.yaml` and the code default). The STALE threshold for live feeds is now `max(30 min, 3 x poll interval)`, so one missed cycle does not flip a row to STALE.

## v5.5 (interaction layer)
- Home page: a short "idea behind AQUAFORECAST" note (4 rotating principles, written for this project, not attributed to any person) and a live line showing how many data feeds are connected and the countdown to the next sync. Edit the text in `HOME_NOTES` in `frontend/index.html`.
- Data & Sources: "Re-check now" and "Check feeds now" now show a plain-language result (what was checked, what changed, why unchanged values are normal because departments publish about monthly); table rows expand to explain how each source updates; countdown to the next automatic sync.
- Red Alert Demo: a TEST send now shows the per-number result on the page (accepted / failed with the reason), and explains when the TEST button is hidden (ALERT_ADMIN_TOKEN missing).

## v5.6 (CWC bulletin of 8 Oct 2026)
- Loaded the Central Water Commission weekly bulletin (178 reservoirs, 08.10.2026). Typed in by hand from the PDF; not auto-fetched. The six reservoirs used are in `data/cwc_bulletin_2026-10-08.csv`.
- Bengaluru starting level 55% (assumed) -> 40.9% = KRS + Kabini combined live storage (0.658 of 1.607 BCM), used as a proxy for the Cauvery allocation pool. Now tagged REPORTED.
- Shared reservoirs now show CWC levels (display only, not in the model pool): Yeleru 60.6% (Kakinada, Visakhapatnam), Pulichintala 42.5% and Nagarjuna Sagar 30.7% (Vijayawada), Singur 13.5% and Nagarjuna Sagar (Hyderabad).
- Unchanged on purpose: Mumbai (BMC 3 Oct data, different capacity definitions), Chennai (none of its six sources are in the 178), Delhi, and the assumed levels for Kakinada, Vijayawada, Hyderabad and Visakhapatnam.
- Data & Sources: the CWC row moved from NOT CONNECTED to REPORTED (8 Oct 2026).

## v5.7 (CWC weekly bulletin, automatic)
- `backend/app/cwc.py`: every poll cycle (at most every `CWC_CHECK_HOURS`, default 6) downloads the bulletin PDF from `CWC_BULLETIN_URL` (or `data/cwc_source.json`), and only when the file changed parses the 178-reservoir table and stores it. Tested on the 08.10.2026 PDF: 178 rows, totals 184.762 / 130.980 BCM match the bulletin.
- Data & Sources: the CWC row shows LIVE once a download and parse has really succeeded; otherwise OFFLINE, NO SYNC YET, FAILED (with the real error) or STALE (no success for 10 days). It never shows LIVE without a sync.
- New bulletins apply automatically: Bengaluru level (KRS + Kabini) and the shared reservoirs (Yeleru, Pulichintala, Nagarjuna Sagar, Singur) update within about a minute, with a toast.
- API: `GET /api/cwc-feed`, `POST /api/cwc-feed/check`. Also listed in `/api/data-health` as "CWC weekly reservoir bulletin". 35 backend tests pass.
- Source link: the CWC portal (rsms.cwc.gov.in) refused scripted access in testing (HTTP 401), so `data/cwc_source.json` points at a Google Drive copy of the bulletin (must be shared "Anyone with the link"). Replace the file at that link each Thursday, or set `CWC_BULLETIN_URL` to any direct PDF link.
- Not verified: the Drive link downloading from your machine (it asked for sign-in in my test), and any CWC direct link. A Drive link that is not public makes the row show FAILED with "download is not a PDF".

## v5.8 (Reservoir Watch tab)
- New tab "Reservoir Watch": the whole CWC bulletin (178 reservoirs) as a real-data view. Region bars (this year, last year, normal), the upstream CWC sources of each city (Yeleru, Pulichintala, Nagarjuna Sagar, Singur, KRS, Kabini, Bhatsa, Upper Vaitarna) with position against normal, and a filterable reservoir table, lowest against normal first.
- Positions use the bulletin's own definitions (close to normal: shortfall up to 20%; deficient: over 20% and up to 60%; highly deficient: over 60%).
- Works without the backend from a built-in 8 Oct 2026 snapshot; with the backend it shows the latest ingested bulletin (`/api/cwc-feed` now returns the reservoir rows).
- The parsed data reproduces the bulletin's own counts: 26 reservoirs at or below 50% of normal, 71 at or below 80%, totals 184.762 / 130.980 BCM. The bulletin's text says 60 reservoirs are above normal; its own table column gives 63.

## v5.9 (validation rigor)
- Validation tab: new "Baseline check" comparing the model with two naive baselines (level stays flat; straight line from the start) on the real Mumbai 2026 and Chennai 2025-26 reports. Result, stated plainly: a straight line beats the uncalibrated model on both events, so no point-forecast skill over extrapolation is claimed; the model's value is explaining causes and testing scenarios.
- New "Data pipeline check": the automatic CWC parser reproduces the bulletin's reservoir count, total capacity and storage, and the 26 / 71 below-normal counts.
- Not done: calibration on multi-year utility history (needs data that is not public in usable form).

## v5.10 (guided demo)
- Demo is now 14 steps (about 3 minutes at 1x): opens on Reservoir Watch with the CWC numbers (26 of 178 below half of normal, South 47% vs 77%, Singur at 18% of normal), then Chennai in detail, backtests, a new honest baseline step, Data & Sources, and a close that states the limit (demand is estimated) and the next step (a one-city pilot).
- Default voice Microsoft Ravi - English (India) when installed, speed 1x.
- Own voice-over recordings are saved per step number, so recordings made before v5.10 no longer line up. Re-record them from the microphone button.

## v6 (learned early-warning model + rolling backtest)
- `backend/app/ml.py`: forecasts each CWC reservoir's storage 1, 2 and 4 weeks ahead with an 80% band. Quantile gradient boosting (q10/q50/q90) on the weekly change in storage, features = storage, the bulletin's own normal and last-year columns, 1/2/4-week changes, season, capacity, and the normal's seasonal change ahead. The band is widened by split-conformal calibration so it is checked, not assumed, to cover 80%.
- Validation is a rolling-origin backtest (expanding window, last 50% of bulletin dates, 4 folds). A fold trains only on rows whose target was already known at the fold start (unit-tested for no look-ahead). Three baselines are reported: level stays flat, 4-week straight line, flat + the normal's seasonal change. Skill = 1 - model error / baseline error, with a 95% bootstrap interval resampled by bulletin date, against persistence AND against the strongest baseline. Alert metrics (precision, recall, false-alarm rate) are reported for all weeks and for **onset events only** (reservoirs that were at or above 80% of normal and fell below it), with event counts.
- The report states its own limits automatically (for example "not clearly better than the strongest baseline" when the interval includes 0). It refuses to report anything with fewer than 52 bulletin dates (status INSUFFICIENT HISTORY).
- **How to produce the real numbers (needs internet, run on your machine):**
  1. Collect archived CWC weekly bulletin PDFs (one per week, ideally 2+ years) into a folder, or list direct PDF links in `bulletin_urls.txt`.
  2. `cd backend && python scripts/backfill_cwc.py --pdf-dir ../bulletins` (or `--urls bulletin_urls.txt`). It reuses the live parser and validation, and lists every failure.
  3. `python scripts/run_backtest.py` writes `data/ml_report.json` (about 1 minute). The Validation tab and `GET /api/ml/validation`, `GET /api/ml/forecast?reservoir=KABINI` then serve it.
- `python scripts/run_backtest.py --synthetic` rehearses the pipeline on synthetic data and writes a separate file that the API never serves; the UI labels any synthetic report as not real.
- Tests: 44 backend tests pass (9 new for this layer, including no-look-ahead, band coverage, determinism and the insufficient-history guard).
- **Status of results: the pipeline is built and tested on synthetic data only. No accuracy figure for real reservoirs exists until step 3 is run. Do not quote numbers before then.**
- Phone numbers in this README and in the tests are now fake placeholders; real recipients go only in `.env`.

## v6.1 (pre-demo check)
- `python backend/scripts/preflight.py [https://your-app.onrender.com]` reports PASS / WARN / FAIL for: backend reachable, each data feed CONNECTED (with the real error text if not), CWC bulletin feed and its age, alert provider (dry run or real), and whether the served ML report is real. It only reads status endpoints and sends no alerts. Run it ~10 minutes before presenting and again on the venue network. Right after a restart, feeds show NO SYNC YET until the first poll finishes (a minute or two); rerun it.

## v6.2 (interactive Sankey and charts)
- **Water balance Sankey** is now interactive. Hover a source or destination: the flow lights up, the rest dims, and a tooltip shows ML/day, share of total flow, change vs day 0 and its status tag (MODELED / ESTIMATED / SIMULATED / ASSUMPTION / REPORTED). Click (or tap) a flow to pin it and open a detail panel with what drives it: reservoir storage shows how many days the usable storage would last at that draw rate (simple division, consistent with the crisis countdown within a few days); residential shows litres per resident per day; leakage has a "what if leakage fell by X%" slider that shows the water freed and the share of the supply gap it covers (arithmetic on the numbers shown, not a re-run of the simulation).
- **Day slider and Play** on the Sankey drive the global day, so the map, KPIs and charts move together.
- **All line charts** now show a crosshair with a dot per series. On the supply/demand, Monte Carlo and reserve charts, clicking a day jumps the whole dashboard to that day.
- Tested in a headless browser (hover, pin, what-if, slider, play, chart click, city change, mobile tap): no page errors. On phones the Sankey scrolls sideways inside its card (existing responsive rule); tap a flow for its details.


## v6.1 (this package)
- Municipal report rebuilt as a government-style A4 situation report: cover and document control, summary for decision-makers, situation with data-basis tags, outlook chart, zone risk, contributing factors, alerting status, action table with suggested owners, decisions requested (tick boxes), data provenance, confidence and limitations, validation evidence, sign-off block, method and glossary annexes. Page numbers and running footer when printed to PDF. A DRAFT watermark appears when inputs are assumed or the backend is offline. Buttons: Print / Save as PDF, Download HTML.
- Fixed a validation bug present in earlier versions: the Mumbai "uncalibrated error" was computed with whichever city was selected. The true value is 7.8 points.
- Data & Sources page no longer shows a blank screen while the map-tile probe runs.
- Docs: docs/DEPLOY.md (redeploy), docs/ALERTS_TROUBLESHOOTING.md (alert messages not arriving).
- Not verified in the build sandbox: live calls to open-meteo, flood-api.open-meteo, NASA POWER, ntfy, CWC. The ML results table in docs/MODEL_CARD.md is still empty until the CWC archive is backfilled.


## v6.6
- Twilio support removed completely. Alert providers are now ntfy (free phone push), webhook and log. Setting NTFY_TOPIC alone turns ntfy on.

## v6.7
- Reservoir data is now LIVE and weekly: the CWC bulletin (released every Thursday) is checked only from Thursday until the new bulletin appears (every 6 h), then not again until the next Thursday. A failed download is retried hourly.
- Bengaluru's level (KRS + Kabini) from each bulletin is also written to the database, so the Python engine and the red-alert check use the same live number as the screen.
- Removed the permanently empty "reservoir levels (upload)" and "government reservoir feed" rows from Data Health unless they are actually used; department feed cadence is now 7 days. Reservoir Watch shows the next expected bulletin date.

## v6.9
- Home screen: the rotating ideas were replaced by one real quote (W. H. Auden, "Thousands have lived without love, not one without water.").
- Red Alert Demo button now ALWAYS works: with no server settings it still plays a siren, shows a desktop notification, and (if a phone topic is typed in the box) pushes straight from the browser to the ntfy app. With NTFY_TOPIC set on the server, the server pushes as well. Fixed: with no phone settings the button used to fail with "no valid numbers".
- New "Check connection" button (Data Trust strip) and /api/diagnostics: tests every outside source and prints the plain reason for any failure (for example college Wi-Fi blocking a site).

## v7.0 (UI polish)
- Home screen: exactly one quote, larger, with no card and no change-quote button; "Run City Simulation" button removed.
- Removed: header "Commands" button (Ctrl+K still works), Command Center alert-card "View" and "Resolve" buttons, Executive View "View full intelligence" button.
- "Sync now" is now a quiet text link beside the sync status instead of a button.

## v7.1 (Reservoir Watch)
- New "Tank Wall": every CWC reservoir drawn as a water tank, filled to its current level with a white line at the 10-year normal (or last year), sorted with the most behind first; reservoirs that feed the app's cities glow.
- New state tile map (schematic cartogram) coloured by each state's average position; click a state to filter the tank wall.
- Auto-written headline from the bulletin (reservoirs below last year, driest state, furthest-behind reservoir) and a switch between "against 10-year normal" and "against last year". All numbers come from the bulletin; nothing is estimated.

## v7.2 (fix: blank Reservoir Watch / sync stuck on "FIRST SYNC RUNNING")
- Root cause: the CWC bulletin download ran while holding the app's shared database lock, so a slow Google Drive response froze every request that needs the database, including the one that fills Reservoir Watch, and delayed the weather sync.
- Fixed: downloads and PDF parsing now run outside the lock (and the government-feed read too); the download has a 60 s TOTAL time limit; Reservoir Watch draws immediately from the built-in snapshot and upgrades to live data only if the server answers within 8 s. A regression test fails on the old code.

## v7.3 (Chennai update + alert fallback)
- Chennai's starting level is now the official six-lake table of 10 Oct 2026: 4,730 of 13,222 mcft = 35.77% (a year earlier 9,363 mcft = 70.8%). The Python engine and the browser both show the countdown falling from 69 to 50 days.
- Reservoir Watch has a new "Chennai's six lakes" card (tank per lake, last-year marker, inflow/outflow, auto-written summary), marked REPORTED with its date.
- Alert: when ntfy.sh throttles the server (HTTP 429 on shared hosting), the page now sends the push straight from the browser if a topic is typed in the box; the server also supports an optional NTFY_TOKEN (free ntfy account) and explains 429 in plain words.
- To update Chennai again: change CHENNAI_LAKES and snap (Chennai) in frontend/index.html and "snap" in data/cities.json together (keep them equal).

## v7.4 (Early action + Road to 2050)
- Save the City now ends with an Early-Action Window: for the current scenario it finds, for each possible start day (12, 10, 8, 6, 4, 2, 1 weeks before projected failure, and now), the cheapest plan that still reaches a 60-day safe horizon. Starting earlier needs a smaller, cheaper plan; late starts become impossible because slow actions (new source 42 days, recycling 28, rain capture 21) have lead times. A staged action plan lists what to start now and the latest day to switch on the fast ones. Lead times are planning assumptions (LEAD in index.html), not measurements.
- Executive View now ends with Road to 2050: scenario arithmetic (not a forecast) showing the extra water a city would need by 2030/2040/2050 to hold today's service level, the share of the modelled actions that uses up, and the year they run out under favourable, your own and stressed assumptions. Sliders are editable.
- Honest limits are printed on both panels: simulated/modelled labels, no guarantee of zero scarcity, replace the inputs with utility data before decisions.

## v7.5 (Andhra Pradesh only)
- The app's cities are now all in Andhra Pradesh: Visakhapatnam, Vijayawada, Kakinada (existing) plus Rajahmundry, Amaravati, Guntur, Nellore, Tirupati and Anantapur. The selector, Data Trust strip, source tables, background sync, alerts and the government-feed list cover these nine only; Reservoir Watch opens on Andhra Pradesh.
- The six new cities are ESTIMATED: population and locations are real, but storage pool, current level, demand (about 135 LPCD x population), supply and zone positions are assumptions to be replaced with each corporation's data (zone positions are schematic). Shared upstream reservoirs (Pulichintala, Nagarjuna Sagar, Somasila, Kandaleru, Sriramsagar, Tungabhadra, Yeleru) take their level from the weekly CWC bulletin.
- Mumbai, Chennai, Bengaluru, Hyderabad and Delhi are hidden (`hid` in the page, `hidden` in data/cities.json): they are not selectable, polled or alerted, and stay only because the Validation page backtests use Mumbai and Chennai's real, dated reports. The Validation page now says so.
- To add another Andhra Pradesh city: add an entry in `data/cities.json` and one in the `CITIES` object in `frontend/index.html` (same fields as Guntur), add it to `data/govt_sources.json`, and, if it draws on a CWC reservoir, to `CITY_SRC`.

## Mirror operations to Notion

AquaForecast keeps SQLite as its system of record. The optional Notion mirror
appends new sign-in, sign-up and sign-out events, AI Analyst and Water Watch runs, Water Watch task events (executed, failed, rejected, undone, whether automatic or by a person), kill-switch and autonomy changes, and
action creation, status and outcome events as they happen. It never copies question text, task titles or texts, owner names, usernames, emails or IP addresses. Action history
shares an `action:<id>` reference. Existing records are not backfilled.

1. Create an internal integration in the same workspace as
   the Notion database that will receive the events.
   Enable Insert content and add the integration under the database's
   **••• → Connections** menu. See the
   [Notion API quickstart](https://developers.notion.com/guides/notion-api/quick-start).
2. Set `AQUA_NOTION_TOKEN` to the integration secret in the backend
   environment. Docker Compose reads the root `.env` file. For a direct
   Uvicorn launch, export the variables in the terminal first. On Render,
   add them under the service's Environment settings. Also set `AQUA_NOTION_DATA_SOURCE_ID` to the id of your own Notion data source (there is no built-in default; without it the mirror stays off). Set `AQUA_NOTION_ENV` to
   Development, Staging or Production to label events.
3. Optionally set `AQUA_NOTION_ACCOUNT_KEY` to a dedicated random secret
   (for example, generate one with `python -c "import secrets; print(secrets.token_hex(32))"`).
   This enables pseudonymous Account IDs for successful sign-ins and known
   sign-outs. Failed sign-ins have no Account ID.
4. Restart the backend. In enforced auth mode, sign in with a development
   account and verify that a Development Sign In record appears in Notion.
   Try an AI Analyst question or update an action to verify those events.
   If rows are missing, check server logs for the Notion HTTP status.

Delivery runs in a bounded in-memory background queue. Saturation, server
restart or delivery failure can leave gaps. The worker retries rate limits
within a bounded delay, and logs uncertain writes without retrying them
to avoid duplicate rows. Credentials, IP addresses, prompts, agent tool
outputs and action notes are excluded from Notion.
