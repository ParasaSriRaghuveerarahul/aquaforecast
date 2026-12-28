# Security

## Reporting a vulnerability
Email the maintainer (see the contact on `/legal.html`) with steps to reproduce. Please do not open a public issue for security bugs. We aim to acknowledge within 3 working days.

## What is protected
| Area | Control |
|---|---|
| Access | Sign-in with roles (viewer < officer < engineer < admin); all write and operational endpoints require a role |
| Passwords | PBKDF2-HMAC-SHA256, 240,000 rounds, per-user salt; policy: 10+ chars, letters and digits; 5 wrong attempts lock an account for 5 minutes |
| Sessions | HMAC-signed token, 8 h (`AQUA_SESSION_HOURS`), HttpOnly + SameSite=Strict cookie (+ `Secure` over HTTPS); password change / disable / demotion revokes at once |
| CSRF | Cookie-authenticated writes must send `X-Requested-With: AQUAFORECAST` |
| Abuse | Per-IP rate limits (reads / writes / sign-in), 1 MB request cap |
| Browser | CSP, `X-Frame-Options: DENY`, `nosniff`, `Referrer-Policy: no-referrer`, HSTS over HTTPS; server text is HTML-escaped in the UI |
| Accountability | Hash-chained audit log; `/api/audit/verify` detects edits |
| Data safety | Daily SQLite backups (14 kept), WAL mode, schema migrations |
| Exports | CSV cells starting with `= + - @` are neutralised (spreadsheet formula injection) |

## Known limitations (be honest with auditors)
- CSP still allows `'unsafe-inline'` scripts because the dashboard uses inline handlers; moving to nonces is planned.
- SQLite single instance: no high availability. PostgreSQL migration is planned (`database/schema.sql`).
- Rate-limit counters are in memory (per process).
- Two-step sign-in (TOTP) is optional per user and not enforced; the TOTP secret is stored unencrypted in the database (encrypt at rest before production). No SSO/LDAP yet.
- No independent penetration test has been done. Before any government deployment obtain a CERT-In-empanelled auditor's VAPT report and host on a MeitY-empanelled cloud / State Data Centre.
- Alert delivery by ntfy.sh is a demo channel; production needs a DLT-registered SMS gateway.
- AI analyst: the API key is read from the server environment only and never sent to the browser; the model sees tool results and the user's question, never citizens' free text; tools are read-only; a model answer is not an operational order. Questions are logged (first 60 characters) in the audit trail. Not yet reviewed by an independent security tester.
- Self sign-up: accounts start as read-only viewers; officer access needs an administrator; engineer and admin cannot be requested. Sign-ups are rate limited per address and audited. There is no email verification yet, so anyone can register with any email address; keep `AQUA_SIGNUP=0` for deployments that should not accept strangers.
- Water Watch agent: it can only create proposals; approvals run one of five allow-listed actions (an unknown action is refused); escalation sends are capped at 5 per hour; a kill switch stops runs; all approvals, rejections and runs are in the audit trail.
