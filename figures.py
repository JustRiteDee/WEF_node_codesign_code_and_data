"""Make Figs 2-7 from results/results.json and results/arrays.npz.

All figures are drawn at their final print width (180 mm, double column) with 8.5-10 pt lettering, and saved as
600-dpi PNG and TIFF, vector PDF and SVG, and an SVG with text converted to outlines (for embedding in Word).
"""
from __future__ import annotations

import json
import os

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
R = json.load(open(os.path.join(ROOT, "results", "results.json")))
A = np.load(os.path.join(ROOT, "results", "arrays.npz"))
OUT = os.path.join(ROOT, "figures")
os.makedirs(OUT, exist_ok=True)
TARGET = R.get("target", 0.90)
W = 7.09                       # 180 mm

BLUE, ORANGE, AQUA = "#1f6fd1", "#e8632a", "#00a383"
SITEC = [BLUE, ORANGE, AQUA]
INK, INK2, GRID = "#111111", "#444444", "#e3e3e3"
FS, FS_TICK, FS_LEG, FS_TITLE = 9, 8.5, 8.5, 10
plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": FS, "axes.labelsize": FS, "axes.titlesize": FS_TITLE,
    "axes.titleweight": "bold", "xtick.labelsize": FS_TICK, "ytick.labelsize": FS_TICK, "legend.fontsize": FS_LEG,
    "axes.edgecolor": INK2, "axes.labelcolor": INK, "xtick.color": INK, "ytick.color": INK,
    "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.7,
    "axes.axisbelow": True, "legend.frameon": False, "lines.linewidth": 1.6, "axes.linewidth": 0.8,
    "xtick.major.width": 0.8, "ytick.major.width": 0.8, "xtick.major.size": 3.5, "ytick.major.size": 3.5,
    "savefig.dpi": 600, "pdf.fonttype": 42, "svg.fonttype": "none", "axes.titlepad": 6})
SITES = R["meta"]["sites"]
BLUES = LinearSegmentedColormap.from_list("b", ["#f2f7fe", "#9dc8f7", "#338ced", "#1757ac", "#0e3d7e"])


def title(a, t):
    a.set_title(t, loc="left", fontsize=FS_TITLE, fontweight="bold")


def save(fig, name):
    base = os.path.join(OUT, os.path.splitext(name)[0])
    fig.savefig(base + ".png", bbox_inches="tight", facecolor="white", dpi=600)
    fig.savefig(base + ".pdf", bbox_inches="tight", facecolor="white")
    fig.savefig(base + ".svg", bbox_inches="tight", facecolor="white")
    fig.savefig(base + ".tif", bbox_inches="tight", facecolor="white", dpi=600, pil_kwargs={"compression": "tiff_lzw"})
    with plt.rc_context({"svg.fonttype": "path"}):            # text as outlines, for embedding in Word
        fig.savefig(base + "_paths.svg", bbox_inches="tight", facecolor="white")
    plt.close(fig)


# ------------------------------------------------------------------ Fig 2
fe = R["frontend"]
fig, ax = plt.subplots(1, 2, figsize=(W, 3.5))
for k, (key, t, fmt) in enumerate([("worst_p10", "(a) Worst-site P10 yield", "{:.3f}"),
                                   ("max_dwater_pct", "(b) Change in abstraction (%)", "{:.1f}")]):
    z = np.array(fe[key])
    a = ax[k]
    a.imshow(z, cmap=BLUES if k == 1 else BLUES.reversed(), aspect="auto", origin="lower")
    a.set_xticks(range(len(fe["sigma"])), [f"{s:g}" for s in fe["sigma"]])
    a.set_yticks(range(len(fe["enob"])), [str(n) for n in fe["enob"]])
    a.set_xlabel("Front-end noise σ$_e$ (PWSI units)")
    a.set_ylabel("ADC resolution (ENOB, bits)")
    title(a, t)
    a.grid(False)
    vmid = (z.max() + z.min()) / 2
    for i in range(z.shape[0]):
        for j in range(z.shape[1]):
            dark = (z[i, j] > vmid) if k == 1 else (z[i, j] < vmid)
            a.text(j, i, fmt.format(z[i, j]), ha="center", va="center", fontsize=8.5, color="white" if dark else INK)
fig.tight_layout(w_pad=2.5)
save(fig, "fig2_frontend.png")

# ------------------------------------------------------------------ Fig 3
J = R["joint"]
rows = [("ideal", "Ideal"), ("limits", "At limits"), ("limits_instrument", "Limits + 14 bit"),
        ("limits_mcu", "Limits + 10 bit"), ("limits_minimal", "Limits + 6 bit"), ("limits_2x", "2× limits")]
fig, ax = plt.subplots(1, 3, figsize=(W, 5.0), sharey=True)
for k, c in enumerate(("S3", "S4", "S4F")):
    a = ax[k]
    for r, (key, _) in enumerate(rows):
        s = J[c][key]
        for i in range(3):
            y = r * 4 + i
            a.barh(y, s["site_p10"][i], color=SITEC[i], height=0.88, edgecolor="white", linewidth=0.6)
            a.plot([s["site_p10_min"][i], s["site_p10_max"][i]], [y, y], color=INK, lw=1.1)
    for i in range(3):
        a.axvline(J["S2"]["site_p10"][i], color=SITEC[i], ls=":", lw=1.3)
    a.axvline(TARGET, color="#333333", ls="--", lw=1.3)
    a.set_xlim(0, 1.02)
    a.set_xticks([0, 0.25, 0.5, 0.75, 1.0], ["0", "0.25", "0.5", "0.75", "1"])
    title(a, ["(a) S3 biosensor", "(b) S4p fusion", "(c) S4 fusion"][k])
    a.set_xlabel("Tomato P10 Y/Y$_m$")
    a.grid(axis="y", visible=False)
ax[0].set_yticks([r * 4 + 1 for r in range(len(rows))], [lab for _, lab in rows])
ax[0].invert_yaxis()
h = [Patch(color=SITEC[i], label=SITES[i]) for i in range(3)]
h += [Line2D([], [], color=INK2, ls=":", lw=1.3, label="S2 soil-sensor P10"),
      Line2D([], [], color="#333333", ls="--", lw=1.3, label=f"{TARGET:.2f} target"),
      Line2D([], [], color=INK, lw=1.1, label="range over 30 seeds")]
fig.legend(handles=h, loc="lower center", ncol=3, bbox_to_anchor=(0.55, -0.01), columnspacing=1.5)
fig.tight_layout(rect=(0, 0.1, 1, 1), w_pad=1.2)
save(fig, "fig3_joint_budget.png")

# ------------------------------------------------------------------ Fig 4
D = R["decomp"]
FACT = ["bio_lag", "bio_drift", "bio_gain_sd", "bio_kappa", "bio_het_sd"]
FLAB = ["Lag", "Decay", "Gain error", "Non-linearity", "Heterogeneity"]
fig = plt.figure(figsize=(W, 6.6))
gs = fig.add_gridspec(2, 2, width_ratios=[1, 1], height_ratios=[1, 0.9], wspace=0.42, hspace=0.5)
a = fig.add_subplot(gs[0, 0])
for k, (c, col) in enumerate((("S3", BLUE), ("S4F", ORANGE))):
    for i, f in enumerate(FACT):
        y = i + (k - 0.5) * 0.36
        a.plot([D[c]["all_but"][f], D[c]["alone"][f]], [y, y], color=col, lw=1.2, alpha=0.6)
        a.plot(D[c]["alone"][f], y, "o", color=col, ms=5.5)
        a.plot(D[c]["all_but"][f], y, "s", mfc="white", mec=col, ms=5.5, mew=1.4)
    a.axvline(J[c]["limits"]["worst_p10"], color=col, ls=":", lw=1.3)
a.axvline(TARGET, color="#333333", ls="--", lw=1.3)
a.set_yticks(range(5), FLAB)
a.invert_yaxis()
a.set_xlabel("Worst-site tomato P10 Y/Y$_m$")
title(a, "(a) One factor vs all but one")
a.grid(axis="y", visible=False)
b = fig.add_subplot(gs[0, 1])
E = R["scaling"]
for c, col in (("S3", BLUE), ("S4F", ORANGE)):
    for lag, ls in ((0, "-"), (1, "--")):
        e = E[f"{c}_lag{lag}"]
        f = np.array(e["f"]) * 100
        b.fill_between(f, e["ci_lo"], e["ci_hi"], color=col, alpha=0.12, lw=0)
        b.plot(f, e["p10"], ls, color=col, marker="o", ms=3.5, label=f"{c.replace('S4F', 'S4')}, lag {lag} d")
b.axhline(TARGET, color="#333333", ls="--", lw=1.3)
b.set_xlabel("All factors (% of one-at-a-time limit)")
b.set_ylabel("Worst-site tomato P10 Y/Y$_m$")
title(b, "(b) Joint scaling")
b.legend(loc="lower left")
c_ = fig.add_subplot(gs[1, 0])
SB = R["sobol"]
x = np.arange(5)
for k, (c, col) in enumerate((("S3", BLUE), ("S4F", ORANGE))):
    c_.barh(x + (k - 0.5) * 0.38, np.clip(SB[c]["ST"], 0, None), height=0.36, color=col, label=c.replace("S4F", "S4"),
            xerr=SB[c]["ST_conf"], error_kw=dict(ecolor=INK, lw=1.1, capsize=0))
c_.set_yticks(x, FLAB)
c_.invert_yaxis()
c_.set_xlabel("Total-order Sobol index S$_T$")
title(c_, "(c) Global sensitivity")
c_.grid(axis="y", visible=False)
c_.legend(loc="lower right")
lg = fig.add_subplot(gs[1, 1])
lg.axis("off")
lg.legend(handles=[Line2D([], [], color=BLUE, lw=2, label="S3 biosensor node"),
                   Line2D([], [], color=ORANGE, lw=2, label="S4 fusion node"),
                   Line2D([], [], marker="o", ls="", color=INK2, ms=5.5, label="(a) only this factor at its limit"),
                   Line2D([], [], marker="s", ls="", mfc="white", mec=INK2, ms=5.5, mew=1.4, label="(a) all limits except this one"),
                   Line2D([], [], color=INK2, ls=":", lw=1.3, label="(a) all five at their limits"),
                   Line2D([], [], color="#333333", ls="--", lw=1.3, label=f"{TARGET:.2f} target"),
                   Patch(color=INK2, alpha=0.15, label="(b) 95% bootstrap interval")],
          loc="center left", fontsize=FS_LEG, labelspacing=0.9)
save(fig, "fig4_decomposition.png")

# ------------------------------------------------------------------ Fig 5
ap = np.concatenate([A["sil_S3"], A["sil_S4"]])
ref, fix = ap[:, 0], ap[:, 1]
m = (ref > 0) | (fix > 0)
fig = plt.figure(figsize=(W, 5.6))
gs = fig.add_gridspec(2, 2, hspace=0.55, wspace=0.35)
a = fig.add_subplot(gs[0, 0])
agree = m & ((ref > 0) == (fix > 0))
a.plot(ref[agree], fix[agree], "o", ms=3, color=BLUE, alpha=0.45, mec="none")
n_tie = int((m & ~agree).sum())
if n_tie:
    a.plot(ref[m & ~agree], fix[m & ~agree], "o", ms=6, mfc="none", mec=ORANGE, mew=1.4, label=f"threshold tie (n = {n_tie})")
lim = max(ref.max(), fix.max()) * 1.05
a.plot([0, lim], [0, lim], color=INK2, lw=1, ls=":")
a.set_xlabel("Float reference depth (mm)")
a.set_ylabel("Integer kernel depth (mm)")
title(a, "(a) Requested depth")
a.text(0.04, 0.96, f"{int(agree.sum()):,} of {int(m.sum()):,}\nirrigation days agree", transform=a.transAxes, va="top",
       fontsize=8.5)
if n_tie:
    a.legend(loc="lower right")
a = fig.add_subplot(gs[0, 1])
a.hist(A["sil_err"], bins=41, color=BLUE, edgecolor="white", linewidth=0.5)
a.set_xlabel("Float − integer depth (mm)")
a.set_ylabel("Irrigation days")
title(a, "(b) Rounding error")
a = fig.add_subplot(gs[1, :])
cyc, cc = A["pil_cycles"], A["pil_ctrl"]
bins = np.linspace(0, cyc.max() * 1.05, 50)
for code, col, lab in ((3, BLUE, "S3"), (4, ORANGE, "S4p"), (5, AQUA, "S4")):
    a.hist(cyc[cc == code], bins=bins, color=col, label=lab, edgecolor="white", linewidth=0.5, alpha=0.85, histtype="stepfilled")
a.set_xlabel("Cortex-M0+ cycles per decision (emulated processor-in-the-loop)")
a.set_ylabel("Decisions (log scale)")
a.set_yscale("log")
title(a, "(c) Execution on an emulated Cortex-M0+")
a.set_ylim(top=a.get_ylim()[1] * 40)
a.legend(loc="upper center", ncol=3)
save(fig, "fig5_firmware.png")

# ------------------------------------------------------------------ Fig 6
N = R["node"]
comps = list(N["modes"]["A"]["components"].keys())
short = ["MCU sleep", "MCU active", "OECT front-end (pulsed)", "OECT front-end (continuous)", "Soil probe", "LoRa uplink",
         "LoRa receive", "Valve"]
cols = ["#b9d6fb", BLUE, ORANGE, "#a8401a", AQUA, "#6a4ce2", "#a597f0", "#f2a600"]
fig = plt.figure(figsize=(W, 6.4))
gs = fig.add_gridspec(2, 2, height_ratios=[1, 1.15], width_ratios=[1.35, 1], hspace=0.75, wspace=0.1)
a = fig.add_subplot(gs[0, :])
for r, mode in enumerate("ABC"):
    left = 0.0
    tot = N["modes"][mode]["total_mwh_day"]
    for k, cname in enumerate(comps):
        v = 100 * N["modes"][mode]["components"][cname] / tot
        if v <= 0:
            continue
        a.barh(r, v, left=left, color=cols[k], edgecolor="white", linewidth=0.9, height=0.62)
        left += v
a.set_xlim(0, 100)
tots = [N["modes"][m_]["total_mwh_day"] for m_ in "ABC"]
a.set_yticks(range(3), [f"A: pulsed, 15 min\n{tots[0]:.1f} mWh d$^{{-1}}$", f"B: pulsed, 5 min\n{tots[1]:.1f} mWh d$^{{-1}}$",
                        f"C: continuous\n{tots[2]:.0f} mWh d$^{{-1}}$"])
a.invert_yaxis()
a.set_xlabel("Share of daily node energy (%)")
title(a, "(a) Daily energy budget by component")
a.grid(axis="y", visible=False)
a.legend(handles=[Patch(color=cols[k], label=short[k]) for k in range(len(comps))], ncol=4, loc="upper center",
         bbox_to_anchor=(0.5, -0.32), columnspacing=1.2, handlelength=1.2)
a = fig.add_subplot(gs[1, 0])
for i, s in enumerate(SITES):
    for mode, ls in (("A", "-"), ("B", "--"), ("C", ":")):
        a.plot(N["panels_wp"], N["storage_mah"][s][mode], ls, color=SITEC[i], marker="o", ms=4.5)
a.set_yscale("log")
a.set_xlabel("Node panel (Wp)")
a.set_ylabel("Minimum LiFePO$_4$ capacity\n(mAh, 80% depth of discharge)")
title(a, "(b) Storage for zero loss of load")
lg = fig.add_subplot(gs[1, 1])
lg.axis("off")
lg.legend(handles=[Line2D([], [], color=SITEC[i], lw=2, label=SITES[i]) for i in range(3)] +
          [Line2D([], [], color=INK2, ls=l, lw=1.6, label=f"Mode {m_}") for m_, l in (("A", "-"), ("B", "--"), ("C", ":"))],
          loc="center left", bbox_to_anchor=(0.12, 0.5), labelspacing=0.9)
save(fig, "fig6_energy.png")

# ------------------------------------------------------------------ Fig 7
NX = R["nexus"]
fig, ax = plt.subplots(1, 2, figsize=(W, 4.1))
for c, col in (("S3", BLUE), ("S4F", ORANGE)):
    for p in NX[c]["points"]:
        over = p["name"].startswith("over")
        kw = dict(ms=5.5, mfc="white" if over else col, mec=col, mew=1.3, ls="")
        ax[0].plot(p["dW_pct"], p["worst_p10"], "o", **kw)
        ax[1].plot(p["dW_pct"], p["dF_pct"], "o", **kw)
ax[0].axhline(TARGET, color="#333333", ls="--", lw=1.3)
ax[0].set_xlabel("Abstraction vs ideal node (%)")
ax[0].set_ylabel("Worst-site P10 Y/Y$_m$")
title(ax[0], "(a) Water vs reliability")
lo = min(min(p["dW_pct"], p["dF_pct"]) for c in ("S3", "S4F") for p in NX[c]["points"]) - 2
hi = max(max(p["dW_pct"], p["dF_pct"]) for c in ("S3", "S4F") for p in NX[c]["points"]) + 2
ax[1].plot([lo, hi], [lo, hi], ":", color=INK2, lw=1.4)
ax[1].annotate("constant water\nproductivity", xy=(-20, -20), xytext=(-13, -28), color=INK2, fontsize=8.5,
               arrowprops=dict(arrowstyle="-", color=INK2, lw=0.8))
ax[1].axhline(0, color=INK2, lw=0.9)
ax[1].axvline(0, color=INK2, lw=0.9)
ax[1].set_xlabel("Abstraction vs ideal node (%)")
ax[1].set_ylabel("Tomato production vs ideal node (%)")
title(ax[1], "(b) Water vs food")
fig.legend(handles=[Line2D([], [], marker="o", ls="", color=BLUE, ms=6, label="S3 biosensor node"),
                    Line2D([], [], marker="o", ls="", color=ORANGE, ms=6, label="S4 fusion node"),
                    Line2D([], [], marker="o", ls="", mfc=INK2, mec=INK2, ms=6, label="under-reading errors (decay, κ < 1)"),
                    Line2D([], [], marker="o", ls="", mfc="white", mec=INK2, mew=1.3, ms=6,
                           label="over-reading errors (sensitisation, κ > 1)")],
           loc="lower center", ncol=2, bbox_to_anchor=(0.5, -0.01), columnspacing=2)
fig.tight_layout(rect=(0, 0.13, 1, 1), w_pad=2.5)
save(fig, "fig7_nexus.png")
print("figures written to", OUT)
