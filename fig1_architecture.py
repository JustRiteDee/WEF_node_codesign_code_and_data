"""Fig. 1: system architecture (vector). Writes figures/fig1_architecture.{png,pdf,svg,tif}."""
import os

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch  # noqa: E402

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "figures")
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 9, "svg.fonttype": "none", "pdf.fonttype": 42})
INK, EDGE, PANEL, PANEL_E = "#333333", "#555555", "#f3f2ef", "#bdbab3"
POWER, SIGNAL, WATER = "#d9822b", "#2a6ebb", "#1a9a87"

fig = plt.figure(figsize=(7.09, 5.3))
ax = fig.add_axes([0, 0, 1, 1])
ax.set_xlim(0, 100)
ax.set_ylim(0, 68.4 * 5.3 / 4.85)
ax.set_ylim(0, 68.4)
ax.axis("off")


def panel(x, y, w, h, title):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=1.2", fc=PANEL, ec=PANEL_E, lw=1))
    ax.text(x + 1.3, y + h - 1.4, title, ha="left", va="top", fontsize=11, fontweight="bold", color=INK)


def box(x, y, w, h, text, ec=EDGE, lw=1.2, fs=9):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=0.6", fc="white", ec=ec, lw=lw, zorder=3))
    ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=fs, color="#111111", zorder=4, linespacing=1.15)
    return dict(l=x, r=x + w, b=y, t=y + h, cx=x + w / 2, cy=y + h / 2)


def arrow(p, q, col, ls="-", both=False, rad=0.0):
    a = FancyArrowPatch(p, q, arrowstyle="<|-|>" if both else "-|>", mutation_scale=10, lw=1.5, color=col,
                        linestyle=ls, shrinkA=0, shrinkB=0, connectionstyle=f"arc3,rad={rad}", zorder=5)
    ax.add_patch(a)


# panels
panel(1.3, 29.5, 30.5, 37.6, "(a) Power and water")
panel(34.0, 1.3, 40.4, 65.8, "(b) Sensing node")
panel(76.6, 29.5, 22.4, 37.6, "(c) Gateway")

# (a) power and water
pv = box(4.5, 55.5, 24, 6.5, "PV array\n0.8–1.3 kWp")
mp = box(4.5, 45.7, 24, 6.5, "MPPT + BLDC\npump drive")
tk = box(4.5, 35.9, 24, 6.5, "Pump → 10 m³\nelevated tank")
vl = box(4.5, 21.4, 24, 6.5, "Latching solenoid\nvalve")
dr = box(4.5, 10.0, 24, 8.3, "Drip laterals\n(0.5 ha)")
arrow((pv["cx"], pv["b"]), (mp["cx"], mp["t"]), POWER)
arrow((mp["cx"], mp["b"]), (tk["cx"], tk["t"]), POWER)
arrow((tk["cx"], tk["b"]), (vl["cx"], vl["t"]), WATER, ls=(0, (3, 2)))
arrow((vl["cx"], vl["b"]), (dr["cx"], dr["t"]), WATER, ls=(0, (3, 2)))

# (b) sensing node
bio = box(37.0, 52.6, 17.0, 8.6, "Plant\nbiosensor\n(stem OECT)")
tia = box(56.5, 52.6, 15.8, 8.6, "Bias DAC +\nTIA")
soil = box(37.0, 40.6, 17.0, 7.4, "Soil probe\n(S4 only)")
adc = box(56.5, 40.6, 15.8, 7.4, "ADC")
mcu = box(41.0, 26.5, 28.0, 10.2, "Low-power MCU\nfixed-point kernel", ec=SIGNAL, lw=1.8, fs=10)
vd = box(37.0, 11.5, 16.2, 7.4, "Valve driver")
lora = box(56.5, 11.5, 15.8, 7.4, "LoRa radio")
sup = box(36.0, 3.2, 36.5, 6.3, "Node supply: PV + LiFePO$_4$ + PMU")
arrow((bio["r"], bio["cy"]), (tia["l"], tia["cy"]), SIGNAL)
arrow((tia["cx"], tia["b"]), (adc["cx"], adc["t"]), SIGNAL)
arrow((soil["cx"], soil["b"]), (mcu["l"] + 7, mcu["t"]), SIGNAL)
arrow((adc["cx"], adc["b"]), (mcu["r"] - 7, mcu["t"]), SIGNAL)
arrow((mcu["l"] + 7, mcu["b"]), (vd["cx"], vd["t"]), SIGNAL)
arrow((mcu["r"] - 7, mcu["b"]), (lora["cx"], lora["t"]), SIGNAL, both=True)
arrow((vd["l"], vd["cy"]), (vl["r"], vl["cy"]), SIGNAL)

# (c) gateway
f1 = box(78.2, 52.6, 19.2, 8.6, "48-h rainfall\nforecast")
f2 = box(78.2, 42.0, 19.2, 8.0, "RAW estimate\n(soil + Kc)")
f3 = box(78.2, 31.2, 19.2, 9.2, "PV-pumpable\nvolume, day+1\n(irradiance fc.)")
arrow((lora["r"], lora["cy"]), (f3["cx"], f3["b"]), SIGNAL, both=True, rad=0.35)

# legend
for k, (lab, col, ls) in enumerate((("Power", POWER, "-"), ("Signal", SIGNAL, "-"), ("Water", WATER, (0, (3, 2))))):
    y = 21.5 - k * 5.0
    arrow((79.5, y), (86.0, y), col, ls=ls)
    ax.text(88.0, y, lab, va="center", fontsize=9.5, color="#111111")

base = os.path.join(OUT, "fig1_architecture")
fig.savefig(base + ".png", dpi=600, facecolor="white")
fig.savefig(base + ".pdf", facecolor="white")
fig.savefig(base + ".svg", facecolor="white")
fig.savefig(base + ".tif", dpi=600, facecolor="white", pil_kwargs={"compression": "tiff_lzw"})
plt.rcParams["svg.fonttype"] = "path"
fig.savefig(base + "_paths.svg", facecolor="white")
print("wrote", base)
