"""Add the nexus points at every 10% step of the joint scaling to results/results.json (same computation as the
J block of run_all.py, which now includes these points). Used once for the reported run so that the long Sobol and
allocation blocks did not have to be repeated; a fresh run_all.py produces the same numbers."""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "experiments"))
import run_all as RA  # noqa: E402

if __name__ == "__main__":
    path = os.path.join(ROOT, "results", "results.json")
    R = json.load(open(path))
    RA.E_SPEC = R["e_spec_kwh_m3"]
    for key in RA.KEYS:
        RA.prep(key)
    FR = [round(x, 2) for x in [i / 10 for i in range(11)]]
    for c in ("S3", "S4", "S4F"):
        have = {p["name"] for p in R["nexus"][c]["points"]}
        todo = [(f"under_f{f}_lag{l}", RA.scaled(f, l)) for f in FR for l in (0, 1) if f"under_f{f}_lag{l}" not in have and f > 0]
        if not todo:
            continue
        res = RA.evaluate([(c, o, RA.SEEDS) for _, o in todo])
        base = R["nexus"][c]["base"]
        for (name, _), (Y, W) in zip(todo, res):
            s = RA.summ(Y, W)
            R["nexus"][c]["points"].append(dict(
                name=name, dW_pct=round(100 * (s["water_m3"] / base["water_m3"] - 1), 2),
                dF_pct=round(100 * (s["tomato_t"] / base["tomato_t"] - 1), 2),
                dWP_pct=round(100 * (s["wp_kg_m3"] / base["wp_kg_m3"] - 1), 2), worst_p10=s["worst_p10"],
                water_m3=s["water_m3"], energy_kwh=s["energy_kwh"], tomato_t=s["tomato_t"], wp=s["wp_kg_m3"]))
            print(c, name, s["worst_p10"], R["nexus"][c]["points"][-1]["dW_pct"])
    json.dump(R, open(path, "w"), indent=1)
