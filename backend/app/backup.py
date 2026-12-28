"""Consistent online backups of the SQLite database (sqlite3 backup API), kept for AQUA_BACKUP_KEEP files (default 14), one per day automatically."""
import os, pathlib, sqlite3, datetime as dt
from .db import conn, LOCK, PATH

def folder():
    d = os.environ.get("AQUA_BACKUP_DIR")
    return pathlib.Path(d) if d else (pathlib.Path(PATH).resolve().parent / "backups")
def keep():
    try: return max(1, int(os.environ.get("AQUA_BACKUP_KEEP", "14")))
    except ValueError: return 14
def listing():
    d = folder()
    return sorted(({"name": f.name, "bytes": f.stat().st_size, "modified": dt.datetime.fromtimestamp(f.stat().st_mtime, dt.timezone.utc).isoformat(timespec="seconds")}
                   for f in d.glob("aqua-*.db")), key=lambda x: x["name"], reverse=True) if d.exists() else []
def run():
    if PATH == ":memory:": raise RuntimeError("in-memory database cannot be backed up")
    d = folder(); d.mkdir(parents=True, exist_ok=True)
    name = "aqua-" + dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%S") + ".db"; dest = d / name
    out = sqlite3.connect(dest)
    try:
        with LOCK: conn().backup(out)
    finally: out.close()
    for old in sorted(d.glob("aqua-*.db"))[:-keep()]: old.unlink(missing_ok=True)
    return dict(name=name, bytes=dest.stat().st_size)
def run_if_due(cities=None):
    """Poller job: takes a backup when the newest one is older than 24 hours."""
    if PATH == ":memory:": return None
    l = listing()
    if l and (dt.datetime.now(dt.timezone.utc) - dt.datetime.fromisoformat(l[0]["modified"])) < dt.timedelta(hours=24): return None
    return run()
