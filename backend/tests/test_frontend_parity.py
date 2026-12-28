"""Frontend check: the browser engine in frontend/index.html must give the same answer as the Python engine (all cities x all scenarios x action levers)."""
import json, pathlib, shutil, subprocess, itertools
import pytest
from app import engine as E
ROOT = pathlib.Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def _sim_source():
    s = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8"); i = s.index("function sim(p){"); depth = 0
    for j in range(i, len(s)):
        depth += (s[j] == "{") - (s[j] == "}")
        if s[j] == "}" and depth == 0: return s[i:j + 1]
    raise AssertionError("could not extract sim()")
def test_browser_engine_matches_python():
    cities = json.loads((ROOT / "data" / "cities.json").read_text()); cases = []
    levers = [dict(), dict(con=40, cap=30), dict(ind=70, rel=20, rec=10, ext=15)]
    for k, c in cities.items():
        for sc, lv in itertools.product(E.SCEN, levers): cases.append(dict(k=k, c=dict(C=c["C"], D=c["D"], S=c["S"], fl=c["fl"]), p={**E.params(c, sc), **lv}))
    js = f"const TM=120;{_sim_source()};const cases={json.dumps(cases)};" + "console.log(JSON.stringify(cases.map(x=>{C=x.c.C;D0=x.c.D;S0=x.c.S;FL=x.c.fl;const o=sim(x.p);return[o.day,o.r.slice(0,121).map(v=>Math.round(v*1e6)/1e6)]})))"
    out = json.loads(subprocess.run(["node", "-e", "var C,D0,S0,FL;" + js], capture_output=True, text=True, check=True).stdout)
    assert len(out) == len(cases) and len(cases) >= 9 * 7 * 3
    for x, (day, r) in zip(cases, out):
        c = cities[x["k"]]; py = E.simulate(c, x["p"])
        assert (day if day is not None else None) == py["day"], x["k"]
        assert max(abs(a - b) for a, b in zip(r, py["reserve_pct"])) < 1e-4, x["k"]
