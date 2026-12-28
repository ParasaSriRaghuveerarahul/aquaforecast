# Government-readiness status (v9.6)

Legend: DONE = implemented and tested in this package · PARTIAL = started, more needed · TODO = not started (needs data, partners or budget).

| # | Area | Status | Notes |
|---|---|---|---|
| 1 | Sign-in, self sign-up (viewer by default, admin approves officer), optional login gate, roles, protected endpoints, two-step sign-in (TOTP) | DONE | 23 tests; optional per user, replay-proof; SSO (department directory) TODO; admin can reset a lost authenticator |
| 2 | Audit trail (tamper-evident) | DONE | |
| 3 | Rate limits, headers, CSP, XSS escaping | DONE / PARTIAL | CSP still has `unsafe-inline` |
| 4 | Incident register, acknowledge, escalation | DONE | Escalation uses the same channel as alerts |
| 5 | CAP 1.2 alert export | DONE | Status "Test" until adopted; Sachet integration is TODO |
| 6 | Public bilingual advisory | DONE | Telugu text should be reviewed by a native speaker |
| 7 | Open-data exports | DONE | |
| 8 | Health, readiness, metrics, JSON logs | DONE | |
| 9 | Backups, migrations, WAL | DONE | PostgreSQL + HA TODO |
| 10 | CI, tests (130 total), lint | DONE | Browser-vs-Python engine parity (189 cases) and a Playwright smoke test of all 11 tabs; deeper UI flow tests TODO |
| 11 | Accessibility (skip link, landmarks, focus, no colour-only status on public page) | PARTIAL | Form controls in the new tabs now have accessible names and live regions; full WCAG audit, chart text alternatives, Telugu staff UI TODO |
| 12 | Legal pages | PARTIAL | Department must fill contact / controller details |
| 13 | Real data feeds (utility, SCADA, groundwater, IMD) | PARTIAL | AP reservoir levels (APWRIMS daily, 5 cities) are read live and a 28 Nov 2026 snapshot is bundled; utility demand/supply, SCADA, groundwater and IMD still need agreements; the feed depends on a third-party republisher until an official endpoint is obtained |
| 14 | Calibration on real history, independent validation, filled model card | TODO | Most important for credibility |
| 15 | Ward-level / tanker / complaint modules | PROTOTYPE | Built in v8.1 on an ILLUSTRATIVE ward split; needs real ward-wise utility data and a complaint-system link |
| 16 | CERT-In VAPT, MeitY-empanelled hosting, DPDP compliance review | TODO | Required before production |
| 17 | Decision Lab (rationing planner, verify-first sensitivity, state stress board, deadline matrix, forecast ledger) | PROTOTYPE | All MODELED; ledger measures stability, not accuracy |
| 18 | Data minimisation for citizen reports | DONE | Reports hold no names or phone numbers and are deleted after 30 days (AQUA_REPORT_RETENTION_DAYS); full DPDP review still TODO |
| 19 | Latest-data freshness shown in Data & Sources | DONE | Dataset "AP reservoir levels (APWRIMS daily)" with status, last success and data-through date |
| 20 | AI analyst agent (read-only tools, AI model optional, rules fallback) | PROTOTYPE | Live AI path untested against the real API; answers always carry model trust; cannot change data |
| 21 | Weekly commissioner brief | DONE | Printable; built from the same tools |
| 22 | Skill gate (trust labels) | DONE | All AP cities UNVALIDATED until real out-of-sample evidence exists |
| 23 | Decision log with outcomes | DONE | Needs real use to mean anything |
| 24 | Depletion bias check (assimilation) | PROTOTYPE | Needs live readings over weeks; advisory only |
| 25 | Full-state AP map | DONE | 26 districts, indicative boundaries; only the 9 modeled cities are plotted |
| 26 | Water Watch agent (observe, investigate, propose, human approval, outcome check) | PROTOTYPE | Rules are simple; needs real pilot use; AI-note path untested against the live API |
| 27 | Database self-check and migrations for every feature table | DONE | SQLite only; PostgreSQL high availability still TODO |
| 28 | Email verification and password reset by email | TODO | Needs a mail service |
| 29 | Six main tabs with sub-tabs (phone-friendly bottom bar) | DONE | Keyboard arrows move between sub-tabs; full accessibility audit still TODO |
| 30 | Agent workflow guide (docs/AGENT_WORKFLOW.md and in-app panel) | DONE | |
