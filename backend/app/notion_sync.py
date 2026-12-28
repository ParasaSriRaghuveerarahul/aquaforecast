"""Optional, best-effort mirror of explicitly selected operational metadata."""
import datetime as dt
import hashlib
import hmac
import json
import logging
import os
import queue
import threading
import time
import urllib.error
import urllib.request
import uuid

SOURCE = ""                      # no built-in default: set AQUA_NOTION_DATA_SOURCE_ID to YOUR Notion data source
URL = "https://api.notion.com/v1/pages"
log = logging.getLogger(__name__)
_pending = queue.Queue(maxsize=256)
_worker_lock = threading.Lock()
_worker = None


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds")


def account_id(username):
    key = os.environ.get("AQUA_NOTION_ACCOUNT_KEY")
    if key and username:
        return hmac.new(key.encode(), username.encode(), hashlib.sha256).hexdigest()
    return None


def _rich(value):
    return [{"type": "text", "text": {"content": str(value)[:2000]}}]


def record(title, kind, *, started=None, ended=None, status=None, reference=None,
           account=None, action=None, outcome=None, agent=None, workflow=None, summary=None):
    token = os.environ.get("AQUA_NOTION_TOKEN", "").strip()
    if not token:
        return
    environment = os.environ.get("AQUA_NOTION_ENV", "Development").strip()
    if environment not in {"Development", "Staging", "Production"}:
        environment = "Development"
    props = {"Record": {"title": _rich(title)}}
    for name, value in {"Type": kind, "Status": status, "Environment": environment,
                        "Login Action": action, "Login Outcome": outcome}.items():
        if value:
            props[name] = {"select": {"name": value}}
    for name, value in {"Event or Run Start": started or now(), "Run End": ended}.items():
        if value:
            props[name] = {"date": {"start": value}}
    for name, value in {"External Reference ID": reference or uuid.uuid4().hex,
                        "Account ID": account, "Agent": agent, "Workflow": workflow,
                        "Summary": summary}.items():
        if value:
            props[name] = {"rich_text": _rich(value)}
    source = os.environ.get("AQUA_NOTION_DATA_SOURCE_ID", "").strip() or SOURCE
    if not source:
        log.warning("Notion mirror is not active: AQUA_NOTION_TOKEN is set but AQUA_NOTION_DATA_SOURCE_ID is empty.")
        return
    try:
        _pending.put_nowait((token, {"parent": {"type": "data_source_id",
                                                "data_source_id": source}, "properties": props}))
    except queue.Full:
        log.warning("Notion mirror queue full. An event was dropped.")
        return
    global _worker
    with _worker_lock:
        if _worker is None or not _worker.is_alive():
            _worker = threading.Thread(target=_drain, daemon=True, name="notion-mirror")
            _worker.start()


def _deliver(token, payload):
    req = urllib.request.Request(URL, data=json.dumps(payload).encode(), method="POST", headers={
        "Authorization": f"Bearer {token}", "Notion-Version": "2025-09-03",
        "Content-Type": "application/json",
    })
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=5):
                return
        except urllib.error.HTTPError as exc:
            code = exc.code
            retry_after = exc.headers.get("Retry-After", "1")
            exc.close()
            if code == 429 and attempt < 2:
                try:
                    delay = float(retry_after)
                except ValueError:
                    delay = 1
                if 0 <= delay <= 60:
                    time.sleep(max(1, delay))
                    continue
            log.warning("Notion mirror write failed (HTTP %d).", code)
            return
        except (OSError, ValueError) as exc:
            # A timeout can happen after Notion created the page. Do not replay it.
            log.warning("Notion mirror delivery unconfirmed (%s).", type(exc).__name__)
            return


def _drain():
    while True:
        token, payload = _pending.get()
        try:
            _deliver(token, payload)
        except Exception as exc:
            log.warning("Notion mirror worker error (%s).", type(exc).__name__)
        finally:
            _pending.task_done()
        time.sleep(0.35)
