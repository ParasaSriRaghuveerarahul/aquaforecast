"""Data assimilation (advisory): once a city has two or more real level readings, compare how far the model says the level should have fallen between them with how far it
really fell. A ratio above 1 means the model over-depletes (the overshoot seen in the Chennai backtest). Reported only; it never silently changes the engine."""
import statistics, datetime as dt
from . import engine as E
from .db import conn
def bias(cid, cities):
    c = cities[cid]
    obs = [(dt.date.fromisoformat(r["date"]), r["storage_pct"]) for r in conn().execute("SELECT date,storage_pct FROM reservoir_observations WHERE city_id=? ORDER BY date", (cid,)).fetchall()]
    pairs = []
    for (d0, p0), (d1, p1) in zip(obs, obs[1:]):
        n = (d1 - d0).days
        if n < 7 or n > E.TM: continue
        p = E.params(c, "now"); p["r0"] = p0 / 100; model = E.simulate(c, p)["reserve_pct"][n]
        obs_drop, model_drop = p0 - p1, p0 - model
        if abs(obs_drop) >= 0.5: pairs.append(dict(from_=d0.isoformat(), to=d1.isoformat(), days=n, observed_drop_pts=round(obs_drop, 2), model_drop_pts=round(model_drop, 2), ratio=round(model_drop / obs_drop, 2) if obs_drop > 0 else None))
    ratios = [x["ratio"] for x in pairs if x["ratio"] is not None]
    if not ratios: return dict(city_id=cid, status="NOT ENOUGH HISTORY", readings=len(obs), pairs=pairs, message="Needs two readings at least 7 days apart with a visible level change. It will start working as live readings accumulate.")
    r = statistics.median(ratios)
    return dict(city_id=cid, status="OK", readings=len(obs), pairs=pairs, median_model_to_observed_depletion=round(r, 2),
                meaning=("The model drains the reservoir faster than reality: its failure date is probably too early." if r > 1.2 else "The model drains the reservoir slower than reality: its failure date is probably too late." if r < 0.8 else "The model's depletion rate is close to what was observed."), advisory="Not applied to the engine automatically.")
