"""Skill gate: says plainly whether a forecast has earned trust. A city is VALIDATED only with real out-of-sample evidence that beats the best baseline
(data/validation_evidence.json). Today no Andhra Pradesh city qualifies, so every number the agent, the brief and the alerts show is marked indicative.
The same rule is applied to the machine-learning report when one exists (95% skill interval must exclude zero at every horizon)."""
import json, pathlib
from . import ml
DATA = pathlib.Path(__file__).parents[2] / "data"; CITIES = {}
def evidence(): return json.loads((DATA / "validation_evidence.json").read_text())
def ml_gate():
    rep = ml.read_report()
    if rep.get("status") != "OK": return dict(ok=False, why=f"ML layer: {rep.get('status')}")
    try:
        lows = [h["methods"]["model"]["vs_best_baseline"]["ci95"][0] for h in rep["horizons"].values()]
        return dict(ok=bool(lows) and min(lows) > 0, why="95% skill interval excludes zero at every horizon" if lows and min(lows) > 0 else "ML skill over the best baseline is not clearly above zero")
    except Exception: return dict(ok=False, why="ML report could not be read for skill")
def city_trust(cid): return "VALIDATED" if evidence()["validated_cities"].get(cid) else "UNVALIDATED"
def status(cid=None):
    ev = evidence(); g = ml_gate()
    return dict(trust=city_trust(cid) if cid else ("VALIDATED" if ev["validated_cities"] else "UNVALIDATED"), rule=ev["rule"], ml=g,
                evidence=[e["name"] + ": a straight-line baseline beat the uncalibrated water-balance model" for e in ev["events"] if e.get("straight_line_beats_uncalibrated_model")],
                meaning="Numbers are indicative: good for comparing options and finding causes, not proven forecasts of the failure date." if city_trust(cid) != "VALIDATED" else "Backed by real out-of-sample evidence.")
def alert_suffix(city_name):
    cid = next((k for k, c in CITIES.items() if c["name"] == city_name), None)
    return "" if cid and city_trust(cid) == "VALIDATED" else " Note: the model is not yet validated for this city; treat the date as indicative."
