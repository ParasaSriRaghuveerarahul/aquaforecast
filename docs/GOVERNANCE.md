# Governance, roles, alert SOP and data dictionary

## Roles
| Role | Can do |
|---|---|
| (public) | Advisory page, CAP feed, open-data CSVs, read-only model pages |
| viewer | Signed-in read access |
| officer | Acknowledge / resolve incidents, run feed checks and diagnostics, send the demo alert |
| engineer | + upload reservoir level data |
| admin | + manage users, read/verify audit log, take backups, send the alert-delivery test |

Keep at least two admins. Give people the lowest role that lets them work. Disable accounts the day someone leaves.

## Red-alert standard operating procedure (proposed: the department must approve it)
1. A city reaches CRITICAL (modelled shortfall within 14 days): an incident opens and the alert goes to the configured recipients.
2. The duty officer signs in (Operations tab) and **acknowledges** within `ALERT_ESCALATE_MIN` (default 60) minutes, adding a note.
3. If nobody acknowledges, ONE escalation message is sent. The incident stays OPEN until someone acknowledges it.
4. The officer checks the latest bulletin / utility readings, decides actions (allocation, tankers, public message), and records them in the note.
5. When the city leaves CRITICAL the incident auto-resolves; an officer may also **resolve** it with a note describing what was done.
6. Monthly: review incidents, false alarms, and acknowledgement times. Verify the audit chain.

## Data dictionary
| Item | Meaning | Status |
|---|---|---|
| `snap` / reserve % | Storage as a fraction of usable capacity (latest uploaded or reported level) | OFFICIAL when from a bulletin / upload; otherwise reported snapshot |
| demand, supply (MLD) | Utility daily demand and supply | ESTIMATED (assumptions in `data/cities.json`) |
| horizon / "day" | Days until modelled supply cannot meet demand (null = none within 120 days) | MODELED |
| status | NORMAL ≥60 d, WATCH 30–59, HIGH RISK 14–29, CRITICAL <14 | Rule |
| CWC bulletin | Weekly national reservoir bulletin, parsed from PDF | OFFICIAL (parsed) |
| Open-Meteo rain/weather | Forecast and archive weather | EXTERNAL MODEL DATA |

Every figure shown to the public carries the "prototype estimate" notice. Do not remove it until the model is calibrated and independently validated (`docs/MODEL_CARD.md`).

## Change control
Schema changes go in `MIGRATIONS` in `backend/app/db.py` (new number, never edit an old one). Run the test suite and CI before every release. Keep a release note per version in `README.md`.
