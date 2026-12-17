"""Run every experiment of the electronics co-design paper on the B-SWIS model (bswis/swis.py).

    python bswis/prepare_data.py        # once: NASA POWER CSVs -> model input files
    python experiments/run_all.py [--quick]

Writes results/results.json and results/arrays.npz. 30 seeds (0..29) for every reported scenario; each
scenario simulates 22 dry-season tomato crops (2001-2022) at each of the three sites.
"""
from __future__ import annotations

import itertools
import json
import os
import subprocess
import sys
import time
from multiprocessing import Pool

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "bswis"))
sys.path.insert(0, os.path.join(ROOT, "firmware", "pil"))
import controllers as C  # noqa: E402
import swis  # noqa: E402

QUICK = "--quick" in sys.argv
DATA = os.path.join(ROOT, "data", "bswis")
OUT = os.path.join(ROOT, "results")
os.makedirs(OUT, exist_ok=True)
KEYS = ["Kano_NG", "Tamale_GH", "Makueni_KE"]
NAMES = ["Kano", "Tamale", "Makueni"]
KWP = {"Kano_NG": 0.8, "Tamale_GH": 1.3, "Makueni_KE": 1.3}
SEEDS = list(range(5 if QUICK else 30))
SEEDS_SCREEN = list(range(3 if QUICK else 10))
TARGET = 0.90
_PREP = {}

# The hourly PV-pump simulation depends only on site, array and head, not on the controller; cache it.
_pv_orig = swis.pv_pump_daily
_PV = {}


def _pv_cached(hghi, dmet, lat, p, H):
    k = (round(lat, 4), p["kwp"], p["tilt"], round(H, 3), p["eta_pump"], p["deg"])
    if k not in _PV:
        _PV[k] = _pv_orig(hghi, dmet, lat, p, H)
    return _PV[k]


swis.pv_pump_daily = _pv_cached


def prep(key):
    if key not in _PREP:
        _PREP[key] = swis.prepare_site(key, dict(swis.DEFAULT, kwp=KWP[key]), data_dir=DATA)
        swis.simulate_site(key, dict(swis.DEFAULT, kwp=KWP[key]), strategies=["S3"], prep=_PREP[key])   # warm PV cache
    return _PREP[key]


# ------------------------------------------------------------------ scenario evaluation
LIMV = dict(bio_lag=1, bio_drift=-0.001, bio_gain_sd=0.2, bio_kappa=0.75, bio_het_sd=0.1)
NEUTRAL = dict(bio_lag=0, bio_drift=0.0, bio_gain_sd=0.0, bio_kappa=1.0, bio_het_sd=0.0)


def scaled(f, lag, sign=-1, **kw):
    return dict(bio_lag=lag, bio_drift=sign * 0.001 * f, bio_gain_sd=0.2 * f,
                bio_kappa=(1 - 0.25 * f) if sign < 0 else (1 + 0.25 * f), bio_het_sd=0.1 * f, **kw)


def fe(enob=None, sig=0.0):
    return dict(bio_add_sd=sig, adc_lsb=(4.0 / 2 ** enob) if enob else 0.0, adc_fs=4.0)


FE_CLASSES = {"instrument": fe(14, 0.005), "mcu": fe(10, 0.025), "minimal": fe(6, 0.1)}


def strat_of(ctrl):
    return ("S4", "fixed") if ctrl == "S4F" else (ctrl, "orig")


def _one(args):
    ctrl, over, seeds = args
    st, fusion = strat_of(ctrl)
    Y = np.zeros((3, len(seeds), 22))
    W = np.zeros((3, len(seeds), 22))
    for i, key in enumerate(KEYS):
        for j, sd in enumerate(seeds):
            p = dict(swis.DEFAULT, kwp=KWP[key], seed=sd, fusion=fusion, **over)
            df, *_ = swis.simulate_site(key, p, strategies=[st], prep=prep(key))
            t = df[df.crop == "tomato"].sort_values("year")
            Y[i, j] = t["Yrel"].values
            W[i, j] = t["pumped"].values
    return Y, W


def evaluate(jobs):
    """jobs: list of (ctrl, overrides, seeds) -> list of (Y, W) arrays (site, seed, season)."""
    with Pool(POOL) as pool:
        return pool.map(_one, jobs, chunksize=1)


E_SPEC = None


def summ(Y, W, boot=False):
    p10 = np.percentile(Y, 10, axis=2)                 # (site, seed)
    sp = p10.mean(axis=1)
    w_site = W.mean(axis=(1, 2))
    out = dict(site_p10=sp.round(4).tolist(), site_p10_min=p10.min(1).round(4).tolist(),
               site_p10_max=p10.max(1).round(4).tolist(), worst_p10=round(float(sp.min()), 4),
               worst_site=NAMES[int(sp.argmin())], seed_sd=round(float(p10[sp.argmin()].std(ddof=1)), 4),
               mean_yield=round(float(Y.mean()), 4), water_m3=round(float(W.mean()), 1),
               water_site_m3=w_site.round(1).tolist(),
               energy_kwh=round(float(np.mean(w_site * np.array(E_SPEC))), 1),
               tomato_t=round(float(Y.mean() * 30 * 0.5), 3))
    out["wp_kg_m3"] = round(1000 * out["tomato_t"] / out["water_m3"], 3)
    if boot:
        rng = np.random.default_rng(2026)
        B = 2000
        v = np.empty(B)
        for b in range(B):
            idx = rng.integers(0, Y.shape[2], Y.shape[2])
            v[b] = np.percentile(Y[:, :, idx], 10, axis=2).mean(axis=1).min()
        out["worst_p10_ci95"] = [round(float(np.percentile(v, 2.5)), 4), round(float(np.percentile(v, 97.5)), 4)]
    return out


def tic(m):
    print(f"[{time.strftime('%H:%M:%S')}] {m}", flush=True)


POOL = 2

if __name__ == "__main__":
    R = {"meta": {"seeds": SEEDS, "sites": NAMES, "n_seasons": 22, "kwp": KWP, "target": TARGET, "quick": QUICK}}
    NPZ = {}
    for key in KEYS:
        prep(key)
    # specific pumping energy of the solar system: PV energy used per m3 pumped (S4p baseline, seed 42)
    es = []
    for key in KEYS:
        df, *_ = swis.simulate_site(key, dict(swis.DEFAULT, kwp=KWP[key]), strategies=["S4"], prep=prep(key))
        t = df[df.crop == "tomato"]
        es.append(float(t.Epv_used.sum() / t.pumped.sum()))
    E_SPEC = es
    R["e_spec_kwh_m3"] = [round(x, 4) for x in es]

    CTRLS = ["S3", "S4", "S4F"]
    cache = {}

    def get(ctrl, over, seeds=None, boot=False):
        seeds = seeds or SEEDS
        k = (ctrl, tuple(sorted(over.items())), tuple(seeds))
        if k not in cache:
            raise KeyError(k)
        Y, W = cache[k]
        return summ(Y, W, boot)

    def batch(items, seeds=None):
        seeds = seeds or SEEDS
        todo = []
        for ctrl, over in items:
            k = (ctrl, tuple(sorted(over.items())), tuple(seeds))
            if k not in cache and k not in [t[0] for t in todo]:
                todo.append((k, (ctrl, over, seeds)))
        if todo:
            res = evaluate([t[1] for t in todo])
            for (k, _), r in zip(todo, res):
                cache[k] = r

    # ---------------------------------------------------------------- A context
    tic("A context")
    batch([(c, {}) for c in ("S0", "S1", "S2", "S3", "S4", "S4F")])
    R["context"] = {c: get(c, {}, boot=True) for c in ("S0", "S1", "S2", "S3", "S4", "S4F")}
    for c in ("S0", "S1", "S2", "S3", "S4", "S4F"):
        Y, W = cache[(c, (), tuple(SEEDS))]
        NPZ[f"ctx_Y_{c}"] = Y
    # ---------------------------------------------------------------- B front-end grid
    tic("B front-end grid")
    ENOBS, SIGS = [4, 6, 8, 10, 12], [0.0, 0.025, 0.05, 0.1, 0.2]
    batch([("S3", fe(n, s)) for n in ENOBS for s in SIGS] + [("S3", fe(None, 0.0))])
    Yi, Wi = cache[("S3", tuple(sorted(fe(None, 0.0).items())), tuple(SEEDS))]
    wi = Wi.mean(axis=(1, 2))
    g_p10, g_dw, g_dy = (np.zeros((5, 5)) for _ in range(3))
    for a, n in enumerate(ENOBS):
        for b, s in enumerate(SIGS):
            Y, W = cache[("S3", tuple(sorted(fe(n, s).items())), tuple(SEEDS))]
            g_p10[a, b] = summ(Y, W)["worst_p10"]
            g_dw[a, b] = 100 * np.max(np.abs(W.mean(axis=(1, 2)) / wi - 1))
            g_dy[a, b] = np.max(np.abs(Y.mean(axis=(1, 2)) - Yi.mean(axis=(1, 2))))
    R["frontend"] = dict(enob=ENOBS, sigma=SIGS, worst_p10=g_p10.round(4).tolist(), max_dwater_pct=g_dw.round(3).tolist(),
                         max_dmeanyield=g_dy.round(4).tolist(), p10_range=[float(g_p10.min()), float(g_p10.max())],
                         max_dwater_all=round(float(g_dw.max()), 3), max_dwater_enob_ge6=round(float(g_dw[1:].max()), 3),
                         max_dmeanyield_all=round(float(g_dy.max()), 4), ideal=summ(Yi, Wi))
    # ---------------------------------------------------------------- C joint budget
    tic("C joint budget")
    LIM = scaled(1.0, 1)
    items = [("S2", {})]
    for c in CTRLS:
        items += [(c, {}), (c, LIM), (c, scaled(2.0, 1))] + [(c, dict(LIM, **v)) for v in FE_CLASSES.values()]
    batch(items)
    J = {"S2": get("S2", {}, boot=True)}
    for c in CTRLS:
        J[c] = {"ideal": get(c, {}, boot=True), "limits": get(c, LIM, boot=True), "limits_2x": get(c, scaled(2.0, 1), boot=True)}
        for k, v in FE_CLASSES.items():
            J[c]["limits_" + k] = get(c, dict(LIM, **v), boot=True)
    R["joint"] = J
    # ---------------------------------------------------------------- D decomposition
    tic("D decomposition")
    FACT = list(LIMV)
    items = []
    for c in CTRLS:
        for f in FACT:
            items += [(c, dict(NEUTRAL, **{f: LIMV[f]})), (c, dict(LIMV, **{f: NEUTRAL[f]}))]
    batch(items)
    R["decomp"] = {c: {"alone": {f: get(c, dict(NEUTRAL, **{f: LIMV[f]}))["worst_p10"] for f in FACT},
                       "all_but": {f: get(c, dict(LIMV, **{f: NEUTRAL[f]}))["worst_p10"] for f in FACT}} for c in CTRLS}
    # ---------------------------------------------------------------- D2 one-at-a-time sweeps
    tic("D2 sweeps")
    import add_sweeps
    R["sweep"] = add_sweeps.sweep()
    # ---------------------------------------------------------------- E joint scaling
    tic("E joint scaling")
    FR = [round(x, 2) for x in np.arange(0, 1.001, 0.1)]
    batch([(c, scaled(f, l)) for c in CTRLS for l in (0, 1) for f in FR])
    E = {}
    for c in CTRLS:
        for l in (0, 1):
            ss = [get(c, scaled(f, l), boot=True) for f in FR]
            vals = [s["worst_p10"] for s in ss]
            fmax = 0.0
            for f, v in zip(FR, vals):
                if v >= TARGET:
                    fmax = f
                else:
                    break
            E[f"{c}_lag{l}"] = dict(f=FR, p10=vals, ci_lo=[s["worst_p10_ci95"][0] for s in ss],
                                    ci_hi=[s["worst_p10_ci95"][1] for s in ss], f_max=fmax,
                                    water=[s["water_m3"] for s in ss])
    R["scaling"] = E
    # ---------------------------------------------------------------- F opposite-sign errors
    tic("F opposite sign")
    items = []
    for c in CTRLS:
        for f in (0.5, 1.0, 2.0):
            items += [(c, scaled(f, 1, -1)), (c, scaled(f, 1, +1)), (c, scaled(f, 1, -1, bio_gain_sign=-1)),
                      (c, scaled(f, 1, +1, bio_gain_sign=+1))]
        items += [(c, dict(bio_kappa=1.25)), (c, dict(bio_drift=0.001)), (c, dict(bio_gain_sd=0.2, bio_gain_sign=1)),
                  (c, dict(bio_gain_sd=0.2, bio_gain_sign=-1)), (c, dict(bio_gain_sd=0.2))]
    batch(items)
    F = {}
    for c in CTRLS:
        F[c] = {}
        for f in (0.5, 1.0, 2.0):
            F[c][f"under_{f}"] = get(c, scaled(f, 1, -1))
            F[c][f"over_{f}"] = get(c, scaled(f, 1, +1))
            F[c][f"under_gainlow_{f}"] = get(c, scaled(f, 1, -1, bio_gain_sign=-1))
            F[c][f"over_gainhigh_{f}"] = get(c, scaled(f, 1, +1, bio_gain_sign=+1))
        F[c]["kappa_1.25"] = get(c, dict(bio_kappa=1.25))
        F[c]["drift_plus"] = get(c, dict(bio_drift=0.001))
        F[c]["gain_high"] = get(c, dict(bio_gain_sd=0.2, bio_gain_sign=1))
        F[c]["gain_low"] = get(c, dict(bio_gain_sd=0.2, bio_gain_sign=-1))
        F[c]["gain_two_sided"] = get(c, dict(bio_gain_sd=0.2))
        F[c]["ideal"] = get(c, {})
    R["opposite"] = F
    # ---------------------------------------------------------------- G autocorrelated noise
    tic("G AR(1)")
    items = []
    for c in CTRLS:
        for phi in (0.0, 0.7, 0.9):
            items += [(c, dict(fe(6, 0.1), bio_ar_phi=phi)), (c, dict(scaled(0.5, 0), bio_ar_phi=phi))]
    batch(items)
    R["ar1"] = {c: {f"phi{phi}_minimal": get(c, dict(fe(6, 0.1), bio_ar_phi=phi))["worst_p10"] for phi in (0.0, 0.7, 0.9)} for c in CTRLS}
    for c in CTRLS:
        R["ar1"][c].update({f"phi{phi}_half": get(c, dict(scaled(0.5, 0), bio_ar_phi=phi))["worst_p10"] for phi in (0.0, 0.7, 0.9)})
    # ---------------------------------------------------------------- J nexus (Fig. 7 / Table 3)
    tic("J nexus")
    NEXS = [("ideal", {})]
    NEXS += [(f"under_f{f}_lag{l}", scaled(f, l)) for f in (0.25, 0.5, 0.75, 1.0, 2.0) for l in (0, 1)]
    NEXS += [(f"under_f{f}_lag{l}", scaled(f, l)) for f in FR if f not in (0.0, 0.5, 1.0) for l in (0, 1)]
    NEXS += [(f"over_f{f}_lag{l}", scaled(f, l, +1)) for f in (0.25, 0.5, 0.75, 1.0, 2.0) for l in (0, 1)]
    NEXS += [(f"allbut_{f}", dict(LIMV, **{f: NEUTRAL[f]})) for f in FACT]
    NEXS += [(f"alone_{f}", dict(NEUTRAL, **{f: LIMV[f]})) for f in FACT]
    batch([(c, o) for c in CTRLS for _, o in NEXS])
    NX = {}
    for c in CTRLS:
        base = get(c, {})
        pts = []
        for name, o in NEXS:
            s = get(c, o)
            pts.append(dict(name=name, dW_pct=round(100 * (s["water_m3"] / base["water_m3"] - 1), 2),
                            dF_pct=round(100 * (s["tomato_t"] / base["tomato_t"] - 1), 2),
                            dWP_pct=round(100 * (s["wp_kg_m3"] / base["wp_kg_m3"] - 1), 2), worst_p10=s["worst_p10"],
                            water_m3=s["water_m3"], energy_kwh=s["energy_kwh"], tomato_t=s["tomato_t"], wp=s["wp_kg_m3"]))
        NX[c] = dict(base=base, points=pts)
    R["nexus"] = NX
    with open(os.path.join(OUT, "results.json"), "w") as f:
        json.dump(R, f, indent=1)
    # ---------------------------------------------------------------- H Sobol
    tic("H Sobol")
    from SALib.analyze import sobol as sobol_an
    from SALib.sample import sobol as sobol_sa
    prob = dict(num_vars=5, names=FACT, bounds=[[0, 2], [-0.001, 0.001], [0, 0.2], [0.75, 1.25], [0, 0.1]])
    NS = 16 if QUICK else 64
    X = sobol_sa.sample(prob, NS, calc_second_order=False, seed=7)
    SOB = {}
    for c in ("S3", "S4F"):
        ov = [dict(bio_lag=int(min(np.floor(x[0]), 1)), bio_drift=float(x[1]), bio_gain_sd=float(x[2]),
                   bio_kappa=float(x[3]), bio_het_sd=float(x[4])) for x in X]
        res = evaluate([(c, o, SEEDS_SCREEN) for o in ov])
        Yv = np.array([summ(Y, W)["worst_p10"] for Y, W in res])
        Wv = np.array([W.mean() for _, W in res])
        si = sobol_an.analyze(prob, Yv, calc_second_order=False, seed=7)
        sw = sobol_an.analyze(prob, Wv, calc_second_order=False, seed=7)
        SOB[c] = dict(names=FACT, S1=np.round(si["S1"], 3).tolist(), S1_conf=np.round(si["S1_conf"], 3).tolist(),
                      ST=np.round(si["ST"], 3).tolist(), ST_conf=np.round(si["ST_conf"], 3).tolist(),
                      ST_water=np.round(sw["ST"], 3).tolist(), n_runs=int(len(X)), N=NS, seeds=len(SEEDS_SCREEN))
        NPZ[f"sobol_Y_{c}"] = Yv
    NPZ["sobol_X"] = X
    R["sobol"] = SOB
    with open(os.path.join(OUT, "results.json"), "w") as f:
        json.dump(R, f, indent=1)
    # ---------------------------------------------------------------- I allocation
    tic("I allocation")
    LV = [0.25, 0.5, 0.75, 1.0]
    AL = {}
    for c in ("S3", "S4F") if not QUICK else ("S3",):
        combos = [(l, fg, fd, fk, fh) for l in (0, 1) for fg, fd, fk, fh in itertools.product(LV, LV, LV, LV)]
        ov = [dict(bio_lag=l, bio_gain_sd=0.2 * fg, bio_drift=-0.001 * fd, bio_kappa=1 - 0.25 * fk, bio_het_sd=0.1 * fh)
              for l, fg, fd, fk, fh in combos]
        res = evaluate([(c, o, SEEDS_SCREEN) for o in ov])
        rows = np.array([list(cb) + [summ(Y, W)["worst_p10"]] for cb, (Y, W) in zip(combos, res)])
        NPZ[f"alloc_{c}"] = rows
        best = {}
        for l in (0, 1):
            fl = rows[(rows[:, 0] == l) & (rows[:, 5] >= TARGET + 0.01)]      # screening margin of 0.01
            if not len(fl):
                best[f"lag{l}"] = None
                continue
            order = np.lexsort((-fl[:, 5], -fl[:, 1:5].sum(axis=1)))
            cands = fl[order[:5]]
            conf = evaluate([(c, dict(bio_lag=int(l), bio_gain_sd=0.2 * r[1], bio_drift=-0.001 * r[2],
                                     bio_kappa=1 - 0.25 * r[3], bio_het_sd=0.1 * r[4]), SEEDS) for r in cands])
            confp = [summ(Y, W, boot=True) for Y, W in conf]
            ok = [(r, s) for r, s in zip(cands, confp) if s["worst_p10"] >= TARGET]
            if ok:
                r, s = ok[0]
                best[f"lag{l}"] = dict(gain_f=r[1], decay_f=r[2], kappa_f=r[3], het_f=r[4], sum_f=float(r[1:5].sum()),
                                       p10=s["worst_p10"], ci=s["worst_p10_ci95"], n_feasible_screen=int(len(fl)))
            else:
                best[f"lag{l}"] = None
            best[f"lag{l}_max_gain_f"] = float(fl[:, 1].max())
        AL[c] = best
    R["allocation"] = AL
    with open(os.path.join(OUT, "results.json"), "w") as f:
        json.dump(R, f, indent=1)
    # ---------------------------------------------------------------- K software-in-the-loop
    tic("K SIL")
    fe_k = FE_CLASSES["mcu"]
    rec = []
    sil = {}
    allpairs = []
    for c in ("S3", "S4", "S4F"):
        st, fusion = strat_of(c)
        pairs = []
        for key in KEYS:
            log = []
            p = dict(swis.DEFAULT, kwp=KWP[key], seed=42, fusion=fusion,
                     ctrl_impl=C.PairCtrl(C.FloatCtrl(fusion), C.KernelCtrl(fusion, record=rec), log), **fe_k)
            swis.simulate_site(key, p, strategies=[st], prep=prep(key))
            pairs += log
        a = np.array(pairs)
        NPZ[f"sil_{c}"] = a
        allpairs.append(a)
        dis = int(((a[:, 0] > 0) != (a[:, 1] > 0)).sum())
        both = (a[:, 0] > 0) & (a[:, 1] > 0)
        err = a[both, 0] - a[both, 1]
        sil[c] = dict(n=int(len(a)), disagree=dis, irr_days=int(((a[:, 0] > 0) | (a[:, 1] > 0)).sum()),
                      err_max=float(np.abs(err).max()), err_rms=float(np.sqrt(np.mean(err ** 2))))
    ap = np.concatenate(allpairs[:2])                                # S3 + S4p (Table 1)
    both = (ap[:, 0] > 0) & (ap[:, 1] > 0)
    sil["S3_S4"] = dict(n=int(len(ap)), disagree=sil["S3"]["disagree"] + sil["S4"]["disagree"],
                        irr_days=sil["S3"]["irr_days"] + sil["S4"]["irr_days"],
                        err_max=float(np.abs(ap[both, 0] - ap[both, 1]).max()),
                        err_rms=float(np.sqrt(np.mean((ap[both, 0] - ap[both, 1]) ** 2))))
    ev = np.concatenate([a[a[:, 0] > 0, 0] for a in allpairs[:2]])
    sil["event_mm_p5_p95"] = [round(float(np.percentile(ev, 5)), 1), round(float(np.percentile(ev, 95)), 1)]
    NPZ["sil_err"] = ap[both, 0] - ap[both, 1]
    # closed loop: float vs kernel, both through the hook, same seeds
    cl = {}
    for c in ("S3", "S4", "S4F"):
        st, fusion = strat_of(c)
        jobs = []
        dec_agree, dirr, dy = 1.0, 0.0, 0.0
        tot_f = tot_k = y_f = y_k = 0.0
        for key in KEYS:
            for sd in SEEDS:
                out = []
                for impl in (C.FloatCtrl(fusion), C.KernelCtrl(fusion)):
                    log = []
                    impl2 = C.PairCtrl(impl, lambda d: 0.0, log)
                    p = dict(swis.DEFAULT, kwp=KWP[key], seed=sd, fusion=fusion, ctrl_impl=impl2, **fe_k)
                    df, *_ = swis.simulate_site(key, p, strategies=[st], prep=prep(key))
                    t = df[df.crop == "tomato"].sort_values("year")
                    out.append((np.array([x[0] > 0 for x in log]), t["Irr_gross"].values, t["Yrel"].values))
                (d0, i0, y0), (d1, i1, y1) = out
                dec_agree = min(dec_agree, float((d0 == d1).mean()))
                dirr = max(dirr, float(np.max(np.abs(i1 / i0 - 1)) * 100))
                dy = max(dy, float(np.max(np.abs(y1 - y0))))
                tot_f += i0.sum(); tot_k += i1.sum(); y_f += y0.sum(); y_k += y1.sum()
        n_s = len(KEYS) * len(SEEDS) * 22
        cl[c] = dict(dec_agree_min=dec_agree, dirr_season_max_pct=dirr, dyield_season_max=dy,
                     dirr_total_pct=100 * (tot_k / tot_f - 1), dyield_mean=(y_k - y_f) / n_s)
    sil["closed_loop"] = cl
    R["sil"] = sil
    VEC = np.array(rec, dtype=np.int32)
    host = C.decide_batch(VEC)
    # ---------------------------------------------------------------- L emulated PIL
    tic("L PIL")
    subprocess.check_call(["bash", os.path.join(ROOT, "firmware", "pil", "build_arm.sh")], stdout=subprocess.DEVNULL)
    from emulate import M0PlusPIL
    pil = M0PlusPIL(os.path.join(ROOT, "build", "arm", "bswis_m0p.elf"))
    mism = 0
    ins = np.empty(len(VEC), dtype=int)
    cyc = np.empty(len(VEC), dtype=int)
    for j in range(len(VEC)):
        r0, n, tr = pil.decide(VEC[j])
        mism += int(r0 != host[j])
        ins[j] = n
        cyc[j] = pil.cycles(tr)
    code = VEC[:, 0]
    bd = os.path.join(ROOT, "build", "arm")
    nums = lambda fn: [int(l.split()[0]) for l in open(os.path.join(bd, fn)).read().split("\n") if l.strip() and l.split()[0].isdigit()]
    R["pil"] = dict(n_vectors=int(len(VEC)), mismatches=mism,
                    instr_max={k: int(ins[code == v].max()) for k, v in (("S3", 3), ("S4", 4), ("S4F", 5))},
                    cycles_max={k: int(cyc[code == v].max()) for k, v in (("S3", 3), ("S4", 4), ("S4F", 5))},
                    cycles_mean=round(float(cyc.mean()), 1), text_m0p=nums("size.txt")[0], text_m4=nums("size.txt")[1],
                    text_m0p_linked=nums("size_linked.txt")[0],
                    helpers=open(os.path.join(bd, "helpers.txt")).read().strip().split("\n"),
                    us_at_16MHz_max=round(float(cyc.max()) / 16.0, 1))
    NPZ["pil_cycles"] = cyc
    NPZ["pil_ctrl"] = code
    # ---------------------------------------------------------------- M node energy
    tic("M node energy")
    LOAD = [("MCU sleep with RTC", 0.002, 86400, 1, 1, 1), ("MCU active (sample + kernel)", 3.0, 0.05, 96, 288, 96),
            ("OECT bias, TIA and ADC (pulsed)", 1.5, 5.0, 96, 288, 0), ("OECT bias, TIA and ADC (continuous)", 1.5, 86400, 0, 0, 1),
            ("Soil-moisture probe (S4)", 20.0, 0.5, 24, 96, 24), ("LoRa uplink, +14 dBm, SF10", 40.0, 0.37, 24, 288, 24),
            ("LoRa receive windows", 11.0, 0.30, 24, 288, 24), ("Latching valve pulses", 600.0, 0.08, 0.6, 0.6, 0.6)]
    V, ETA = 3.3, 0.85
    modes = {}
    for m, col in zip("ABC", (3, 4, 5)):
        comp = {r[0]: V * r[1] * r[2] * r[col] / 3600 / ETA for r in LOAD}
        modes[m] = dict(total_mwh_day=round(sum(comp.values()), 3), components={k: round(v, 4) for k, v in comp.items()})
    sh = lambda m, keys: round(sum(modes[m]["components"][k] for k in keys) / modes[m]["total_mwh_day"], 3)
    FEK = ["OECT bias, TIA and ADC (pulsed)", "OECT bias, TIA and ADC (continuous)"]
    RK = ["LoRa uplink, +14 dBm, SF10", "LoRa receive windows"]
    panels = [0.1, 0.15, 0.25, 0.5, 1.0]
    PR, CV, DOD = 0.70, 3.2, 0.80
    stor, gen = {}, {}
    for key, nm in zip(KEYS, NAMES):
        g = prep(key)[2].values                                    # hourly GHI, W m-2
        gen[nm] = round(float(0.25 * g.sum() * PR / (len(g) / 24)), 1)
        stor[nm] = {}
        for m in "ABC":
            L = modes[m]["total_mwh_day"] / 24
            caps = []
            for pw in panels:
                net = pw * g * PR - L
                s = smax = 0.0
                for x in net:
                    s = max(0.0, s - x)
                    smax = max(smax, s)
                caps.append(round(smax / CV / DOD, 3))
            stor[nm][m] = caps
    hours = int(len(prep(KEYS[0])[2]))
    season_days = 135
    node_season_wh = {m: modes[m]["total_mwh_day"] * season_days / 1000 for m in modes}
    pump_kwh_S4 = [R["context"]["S4"]["water_site_m3"][i] * E_SPEC[i] for i in range(3)]
    kernel_us = float(cyc.max()) / 16.0
    R["node"] = dict(modes=modes, frontend_share={m: sh(m, FEK) for m in modes}, radio_share={m: sh(m, RK) for m in modes},
                     panels_wp=panels, gen_mwh_day_0p25wp=gen, storage_mah=stor, hours=hours, season_days=season_days,
                     node_season_wh={k: round(v, 3) for k, v in node_season_wh.items()},
                     pump_kwh_season_S4=[round(x, 1) for x in pump_kwh_S4],
                     modeC_pct_of_least_pump=round(100 * node_season_wh["C"] / 1000 / min(pump_kwh_S4), 4),
                     modeA_frac_of_mean_pump=node_season_wh["A"] / 1000 / float(np.mean(pump_kwh_S4)),
                     kernel_us_max_16MHz=round(kernel_us, 1),
                     kernel_share_of_active_window=round(kernel_us / 50000.0, 5))
    with open(os.path.join(OUT, "results.json"), "w") as f:
        json.dump(R, f, indent=1)
    np.savez_compressed(os.path.join(OUT, "arrays.npz"), **NPZ)
    tic("done")
