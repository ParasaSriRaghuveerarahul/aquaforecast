"""One rule for the starting reservoir level: when a real reading exists for a city, every tool (agent, wards, stress, deadlines, sensitivity, index) starts the 'latest level' case from it;
otherwise from the bundled estimate in data/cities.json. Scenarios other than 'now' keep their own assumed starting level."""
from .db import conn
CITIES = {}
def start_level(c, scenario):
    if scenario != "now": return None
    cid = next((k for k, v in CITIES.items() if v is c), None)
    if not cid: return None
    r = conn().execute("SELECT storage_pct FROM reservoir_observations WHERE city_id=? ORDER BY date DESC LIMIT 1", (cid,)).fetchone()
    return r[0] / 100 if r else None
def params(E, c, scenario):
    p = E.params(c, scenario); lv = start_level(c, scenario)
    if lv is not None: p["r0"] = lv
    return p
