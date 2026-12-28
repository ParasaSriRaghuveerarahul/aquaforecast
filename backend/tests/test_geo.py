"""Data-quality check for the full-state map: 26 AP districts, valid shapes, and every Andhra Pradesh city really falls inside a district."""
import json, pathlib
ROOT = pathlib.Path(__file__).resolve().parents[2]
def _ap():
    s = (ROOT / "frontend" / "ap.js").read_text(encoding="utf-8"); return json.loads(s[s.index("window.APGEO=") + len("window.APGEO="):].rstrip().rstrip(";"))
def _in_ring(p, r):
    c = False; j = len(r) - 1
    for i in range(len(r)):
        a, b = r[i], r[j]
        if (a[1] > p[1]) != (b[1] > p[1]) and p[0] < (b[0] - a[0]) * (p[1] - a[1]) / (b[1] - a[1]) + a[0]: c = not c
        j = i
    return c
def _inside(p, g): return any(_in_ring(p, q[0]) and not any(_in_ring(p, h) for h in q[1:]) for q in ([g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"]))
def test_ap_has_26_valid_districts():
    f = _ap()["features"]; names = [x["properties"]["n"] for x in f]
    assert len(f) == 26 and len(set(names)) == 26 and {"Visakhapatnam", "Nellore", "Anantapur", "Tirupati", "NTR", "Guntur", "Kakinada"} <= set(names)
    for x in f:
        assert x["geometry"]["type"] in ("Polygon", "MultiPolygon")
        for q in ([x["geometry"]["coordinates"]] if x["geometry"]["type"] == "Polygon" else x["geometry"]["coordinates"]):
            assert len(q[0]) >= 4 and all(12.0 < y < 20.5 and 76.0 < xx < 85.5 for xx, y in q[0])
def test_every_ap_city_falls_inside_a_district():
    cities = json.loads((ROOT / "data" / "cities.json").read_text()); feats = _ap()["features"]; ap = {k: c for k, c in cities.items() if "andhra" in c["state"].lower()}
    assert len(ap) == 9
    for k, c in ap.items(): assert any(_inside([c["lon"], c["lat"]], f["geometry"]) for f in feats), k
    for k in ("hyd", "maa", "blr"): assert not any(_inside([cities[k]["lon"], cities[k]["lat"]], f["geometry"]) for f in feats), k      # other states stay out
