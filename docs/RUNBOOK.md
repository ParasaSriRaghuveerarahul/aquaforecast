# Runbook

| Situation | What to do |
|---|---|
| Is it up? | `GET /healthz` (alive) and `/readyz` (database ok, failing jobs listed). Metrics: `/metrics` |
| Forgot the admin password | Another admin resets it on the Operations tab. If there is no other admin: stop the server, run `sqlite3 aqua.db "DELETE FROM users"`, then start with `AQUA_ADMIN_PASSWORD` set. The first admin is re-created only when the users table is empty (existing users must be re-added) |
| Account locked | Wait 5 minutes, or an admin can reset the password on the Operations tab |
| Suspected tampering | Operations → Audit log → "Verify integrity". A failure names the first bad entry id. Restore the latest backup |
| Restore a backup | Stop the server, copy `backups/aqua-<time>.db` over the database file, start again |
| Take a backup now | Operations → "Back up database now" (also automatic daily) |
| Alerts not arriving | Red Alert Demo page shows the per-number result; see `docs/ALERTS_TROUBLESHOOTING.md` |
| Many 429 errors | Behind a proxy set `AQUA_TRUST_PROXY=1`; raise `AQUA_RATE_READ` if a whole office shares one IP |
| Rotate session secret | Change `AQUA_SECRET` and restart: everyone is signed out |
| Logs | JSON lines on stdout; each response carries `X-Request-ID` to correlate |
