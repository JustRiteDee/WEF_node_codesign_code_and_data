"""One-at-a-time sweeps of the five transducer factors (S3, 30 seeds), merged into results/results.json as R["sweep"].
The same block is part of run_all.py (block D2); this script adds it to an existing results file."""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "experiments"))
import run_all as RA  # noqa: E402

LEVELS = {"bio_lag": [0, 1, 2, 3], "bio_drift": [0.0, -0.0005, -0.001, -0.002, -0.003],
          "bio_gain_sd": [0.0, 0.1, 0.2, 0.3, 0.4], "bio_kappa": [1.0, 0.875, 0.75, 0.6, 0.5],
          "bio_het_sd": [0.0, 0.05, 0.1, 0.2, 0.3]}


def sweep():
    jobs, keys = [], []
    for f, lv in LEVELS.items():
        for v in lv:
            jobs.append(("S3", {f: v}, RA.SEEDS))
            keys.append((f, v))
    res = RA.evaluate(jobs)
    out = {f: {"levels": LEVELS[f], "worst_p10": [], "ci": []} for f in LEVELS}
    for (f, v), (Y, W) in zip(keys, res):
        s = RA.summ(Y, W, boot=True)
        out[f]["worst_p10"].append(s["worst_p10"])
        out[f]["ci"].append(s["worst_p10_ci95"])
    return out


if __name__ == "__main__":
    path = os.path.join(ROOT, "results", "results.json")
    R = json.load(open(path))
    RA.E_SPEC = R["e_spec_kwh_m3"]
    for k in RA.KEYS:
        RA.prep(k)
    R["sweep"] = sweep()
    json.dump(R, open(path, "w"), indent=1)
    for f, d in R["sweep"].items():
        print(f, list(zip(d["levels"], d["worst_p10"])))
