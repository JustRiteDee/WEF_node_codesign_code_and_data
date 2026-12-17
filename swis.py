"""
swis.py - Biosensor-enabled Solar smart Water-Irrigation Simulator (B-SWIS)

Options added for the electronics co-design study are marked "# [EXT]"; their defaults leave the baseline
model unchanged:
  bio_gain_sign  0 (two-sided per-season gain error, default); +1 / -1 one-sided (gain >= 1 / <= 1)
  bio_gain_min   lower truncation of the gain (default 0.1; never reached at gain SD <= 0.2)
  bio_ar_phi     AR(1) coefficient of the multiplicative physiological noise (default 0 = independent days)
  fusion         "orig" (controller S4p: biosensor-triggered, v_b proportional to the biosensor reading) or
                 "fixed" (controller S4: decision and depth on the fused estimate, reading-independent v_b)
 
Open, reproducible techno-economic model of a solar photovoltaic (PV) smart
irrigation system for smallholders, coupling:
  (1) an hourly PV-pump-tank energy/hydraulic model driven by NASA POWER CERES
      SYN1deg irradiance and MERRA-2 meteorology,
  (2) a daily FAO-56 root-zone soil water balance with water-stress coefficient Ks,
  (3) stage-wise FAO-33 yield response to water (Ky),
  (4) five irrigation-control strategies, including a plant-biosensor controller
      and a biosensor + soil-sensor + forecast + energy-aware (nexus) controller,
  (5) life-cycle cost, NPV/IRR/LCOW and a Water-Energy-Food nexus index (WEFNI).
 
All units SI unless stated: mm for water depth, m3 for volume, kWh for energy, USD.
"""
import numpy as np
import pandas as pd
 
# ----------------------------------------------------------------------------
# 1. Site, soil, crop and system parameters
# ----------------------------------------------------------------------------
SITES = {
    # lat, lon, elevation (m), soil (thetaFC, thetaWP), static water level (m),
    # tomato transplant DOY, maize sowing DOY, NASA POWER file prefix
    "Kano_NG":    dict(name="Kano, Nigeria (Sudan savanna)", lat=12.00, lon=8.52, z=480,
                       fc=0.22, wp=0.10, swl=6.0, tom_doy=319, mz_doy=166),
    "Tamale_GH":  dict(name="Tamale, Ghana (Guinea savanna)", lat=9.40, lon=-0.85, z=170,
                       fc=0.27, wp=0.12, swl=8.0, tom_doy=305, mz_doy=152),
    "Makueni_KE": dict(name="Makueni, Kenya (semi-arid, bimodal)", lat=-1.80, lon=37.62, z=1150,
                       fc=0.28, wp=0.14, swl=15.0, tom_doy=182, mz_doy=79),
}
 
# FAO-56 / Pereira et al. (2021) crop parameters; Ky per stage after Doorenbos & Kassam (FAO-33)
CROPS = {
    "tomato": dict(L=[30, 40, 40, 25], Kc=[0.60, 1.15, 0.80], Zr=[0.25, 0.70], p=0.40, h=0.6,
                   Ky=[0.40, 1.10, 0.80, 0.40], Ym=30.0, price=250.0, opex_ha=1200.0),
    "maize":  dict(L=[20, 35, 40, 25], Kc=[0.30, 1.20, 0.35], Zr=[0.30, 1.00], p=0.55, h=2.0,
                   Ky=[0.40, 1.50, 0.50, 0.20], Ym=5.0, price=300.0, opex_ha=500.0),
}
 
DEFAULT = dict(
    area_ha=0.5,            # irrigated plot
    kwp=1.0,                # PV array size (kWp)
    tilt=12.0,              # module tilt (deg), equator facing
    gamma=-0.004,           # PV power temperature coefficient (1/K)
    noct=45.0,              # nominal operating cell temperature (C)
    loss_soil=0.03, loss_misc=0.05, eta_mppt=0.95,
    deg=0.007,              # PV degradation per year (Jordan & Kurtz 2013)
    eta_pump=0.45,          # peak wire-to-water efficiency of DC submersible pump
    pmin_frac=0.15,         # pump cut-in at 15 % of rated power
    drawdown=2.0, tank_h=3.0, friction=1.0,   # head components (m)
    tank_m3=10.0,           # elevated storage tank (m3)
    ea_drip=0.90, ea_furrow=0.60,
    cn=75.0,                # SCS curve number for runoff
    petrol_eff=0.08,        # fuel-to-water efficiency of small petrol pump
    petrol_flow=12.0,       # m3/h
    sms_sd=0.015, sms_bias_sd=0.02,   # soil sensor random / calibration error (m3/m3)
    bio_sd=0.10,            # biosensor relative noise on plant water-status index (-)
    fc_pod=0.75, fc_far=0.10,          # rainfall forecast skill (S4)
    # biosensor non-idealities (robustness experiments; all zero / one in the baseline)
    bio_lag=0,              # signal lag (days)
    bio_drift=0.0,          # multiplicative drift per day since installation (-/d)
    bio_gain_sd=0.0,        # per-season calibration gain error SD (-)
    bio_kappa=1.0,          # non-linear (saturating, kappa<1) or expansive (kappa>1) response exponent
    bio_het_sd=0.0,         # SD of the monitored plant's effective root-zone capacity relative to the field mean
    prog_shift=0,           # days by which actual planting lags the date assumed when programming timers (S1, S1b)
    bio_gain_sign=0,        # [EXT] 0 two-sided, +1 gain >= 1 only, -1 gain <= 1 only
    bio_gain_min=0.1,       # [EXT] truncation of the gain
    bio_ar_phi=0.0,         # [EXT] AR(1) coefficient of the physiological noise
    fusion="orig",          # [EXT] "orig" (S4p) or "fixed" (S4)
    seed=42,
)
 
STRATS = ["S0", "S1", "S2", "S3", "S4"]
STRAT_NAMES = {
    "S0": "S0 Petrol pump, calendar furrow",
    "S1": "S1 Solar PV, fixed-timer drip",
    "S1b": "S1b Solar PV, ET-climatology timer",
    "S2": "S2 Solar PV + soil-moisture sensor",
    "S3": "S3 Solar PV + plant biosensor",
    "S4": "S4 Solar PV + bio/soil fusion + forecast (nexus)",
}
 
# ----------------------------------------------------------------------------
# 2. Weather and FAO-56 reference evapotranspiration
# ----------------------------------------------------------------------------
def load_site(site, data_dir="data"):
    d = pd.read_csv(f"{data_dir}/{site}_daily.csv", parse_dates=["time"], index_col="time")
    d = d.interpolate(limit=5).bfill().ffill()
    d["Rs"] = d["ALLSKY_SFC_SW_DWN"] * 0.0864          # W m-2 (daily mean) -> MJ m-2 d-1
    h = pd.read_csv(f"{data_dir}/{site}_hourly_ghi.csv", parse_dates=["time"], index_col="time")
    h = h["ALLSKY_SFC_SW_DWN"].clip(lower=0).interpolate(limit=3).fillna(0.0)
    return d, h
 
 
def es(T):
    return 0.6108 * np.exp(17.27 * T / (T + 237.3))
 
 
def et0_pm(d, lat, z):
    """FAO-56 Penman-Monteith daily reference ET (mm/d), Allen et al. (1998) Eqs. 6-40."""
    Tmax, Tmin = d["T2M_MAX"].values, d["T2M_MIN"].values
    Tm = (Tmax + Tmin) / 2
    P = 101.3 * ((293 - 0.0065 * z) / 293) ** 5.26
    gam = 0.000665 * P
    delta = 4098 * es(Tm) / (Tm + 237.3) ** 2
    e_s = (es(Tmax) + es(Tmin)) / 2
    e_a = es(d["T2MDEW"].values)
    u2 = d["WS2M"].values
    J = d.index.dayofyear.values
    phi = np.radians(lat)
    dr = 1 + 0.033 * np.cos(2 * np.pi * J / 365)
    dec = 0.409 * np.sin(2 * np.pi * J / 365 - 1.39)
    ws = np.arccos(np.clip(-np.tan(phi) * np.tan(dec), -1, 1))
    Ra = 24 * 60 / np.pi * 0.0820 * dr * (ws * np.sin(phi) * np.sin(dec) + np.cos(phi) * np.cos(dec) * np.sin(ws))
    Rs = d["Rs"].values
    Rso = (0.75 + 2e-5 * z) * Ra
    Rns = 0.77 * Rs
    sig = 4.903e-9
    Rnl = sig * ((Tmax + 273.16) ** 4 + (Tmin + 273.16) ** 4) / 2 * (0.34 - 0.14 * np.sqrt(np.maximum(e_a, 0))) \
        * (1.35 * np.clip(Rs / Rso, 0.25, 1.0) - 0.35)
    Rn = Rns - Rnl
    et0 = (0.408 * delta * Rn + gam * 900 / (Tm + 273) * u2 * (e_s - e_a)) / (delta + gam * (1 + 0.34 * u2))
    hg = 0.0023 * (Tm + 17.8) * np.sqrt(np.maximum(Tmax - Tmin, 0)) * Ra * 0.408   # Hargreaves-Samani check
    rhmin = np.clip(100 * e_a / es(Tmax), 5, 100)
    return np.maximum(et0, 0.1), hg, Ra, rhmin
 
# ----------------------------------------------------------------------------
# 3. Hourly PV -> pump -> water model
# ----------------------------------------------------------------------------
def pv_pump_daily(hghi, dmet, lat, p, H):
    """Return daily pumpable volume (m3) and PV DC energy (kWh) for array p['kwp'] at head H (m)."""
    t = hghi.index
    n = t.dayofyear.values
    hr = t.hour.values + 0.5                                   # local solar time mid-hour
    phi, beta = np.radians(lat), np.radians(p["tilt"])
    dec = np.radians(23.45) * np.sin(2 * np.pi * (284 + n) / 365)
    w = np.radians(15 * (hr - 12))
    cz = np.sin(phi) * np.sin(dec) + np.cos(phi) * np.cos(dec) * np.cos(w)
    I0 = 1367 * (1 + 0.033 * np.cos(2 * np.pi * n / 365)) * np.maximum(cz, 0)
    G = hghi.values
    kt = np.where(I0 > 10, np.clip(G / np.maximum(I0, 1), 0, 1), 0)
    # Erbs et al. (1982) diffuse fraction
    fd = np.where(kt <= 0.22, 1 - 0.09 * kt,
         np.where(kt <= 0.80, 0.9511 - 0.1604 * kt + 4.388 * kt**2 - 16.638 * kt**3 + 12.336 * kt**4, 0.165))
    Gd, Gb = G * fd, G * (1 - fd)
    phit = phi - np.sign(phi) * beta                            # equator-facing tilt
    ct = np.sin(phit) * np.sin(dec) + np.cos(phit) * np.cos(dec) * np.cos(w)
    Rb = np.where(cz > 0.087, np.clip(np.maximum(ct, 0) / np.maximum(cz, 1e-3), 0, 5), 0)
    poa = Gb * Rb + Gd * (1 + np.cos(beta)) / 2 + G * 0.2 * (1 - np.cos(beta)) / 2
    # hourly air temperature from daily extremes (cosine, Tmax at 15 h)
    dd = dmet.reindex(t.normalize())
    Ta = (dd["T2M_MAX"].values + dd["T2M_MIN"].values) / 2 + \
         (dd["T2M_MAX"].values - dd["T2M_MIN"].values) / 2 * np.cos(2 * np.pi * (hr - 15) / 24)
    Tc = Ta + (p["noct"] - 20) / 800 * poa
    age = (t.year.values - t.year.values.min())
    Pdc = p["kwp"] * poa / 1000 * (1 + p["gamma"] * (Tc - 25)) * (1 - p["loss_soil"]) * (1 - p["loss_misc"]) \
        * (1 - p["deg"]) ** age                                  # annual degradation, project year = record year
    Pdc = np.maximum(Pdc, 0)
    Prated = p["kwp"]
    Pin = np.minimum(Pdc * p["eta_mppt"], Prated)
    x = Pin / Prated
    eta = np.where(x >= p["pmin_frac"], p["eta_pump"] * (1 - 0.6 * (1 - x) ** 2), 0.0)
    Q = eta * Pin * 1000 * 3600 / (1000 * 9.81 * H)               # m3 per hour
    out = pd.DataFrame({"Q": Q, "Pdc": Pdc, "Pin": np.where(eta > 0, Pin, 0)}, index=t)
    daily = out.resample("D").sum()
    return daily["Q"], daily["Pdc"], daily["Pin"], poa
 
 
# ----------------------------------------------------------------------------
# 4. Crop season helpers (FAO-56 single Kc with climatic adjustment)
# ----------------------------------------------------------------------------
def crop_curves(crop, u2, rhmin):
    c = CROPS[crop]
    L = c["L"]
    N = sum(L)
    adj = lambda k: k + (0.04 * (u2 - 2) - 0.004 * (rhmin - 45)) * (c["h"] / 3) ** 0.3 if k >= 0.45 else k
    kini, kmid, kend = c["Kc"][0], adj(c["Kc"][1]), adj(c["Kc"][2])
    kc, zr, stage = np.zeros(N), np.zeros(N), np.zeros(N, dtype=int)
    e1, e2, e3 = L[0], L[0] + L[1], L[0] + L[1] + L[2]
    for i in range(N):
        if i < e1:
            kc[i], stage[i] = kini, 0
        elif i < e2:
            kc[i], stage[i] = kini + (kmid - kini) * (i - e1) / L[1], 1
        elif i < e3:
            kc[i], stage[i] = kmid, 2
        else:
            kc[i], stage[i] = kmid + (kend - kmid) * (i - e3) / L[3], 3
        zr[i] = c["Zr"][0] + (c["Zr"][1] - c["Zr"][0]) * min(1.0, i / e2)
    return kc, zr, stage
 
 
def runoff_scs(P, cn):
    S = 25400 / cn - 254
    return np.where(P > 0.2 * S, (P - 0.2 * S) ** 2 / (P + 0.8 * S), 0.0)
 
# ----------------------------------------------------------------------------
# 5. Season simulation under one control strategy
# ----------------------------------------------------------------------------
def simulate_season(strategy, crop, w, pump_cap, site, p, rng, Dr0_frac=0.0, tank0=0.0, et0_clim=None, trace=False):
    """
    w: DataFrame (season days) with ET0, P, u2, rhmin; pump_cap: daily PV-pumpable m3 (Series aligned).
    Returns dict of season totals.
    """
    c = CROPS[crop]
    N = sum(c["L"])
    kc, zr, stage = crop_curves(crop, float(w["u2"].mean()), float(w["rhmin"].mean()))
    taw_coef = 1000 * (site["fc"] - site["wp"])
    A = p["area_ha"] * 1e4                                      # m2; 1 mm = A/1000 m3
    mm2m3 = A / 1000.0
    solar = strategy not in ("S0", "SD")                        # SD: unconstrained fixed-fraction ETc replacement (validation only)
    ea = p["ea_furrow"] if strategy == "S0" else p["ea_drip"]
    et0, P = w["ET0"].values[:N], w["P"].values[:N]
    RO = runoff_scs(P, p["cn"])
    cap = pump_cap.values[:N] if solar else np.full(N, 1e9)
    bias = rng.normal(0, p["sms_bias_sd"])                      # per-season soil-sensor calibration bias
    # forecast of rain in next 2 days (S4)
    P2 = np.array([P[i + 1:i + 3].sum() for i in range(N)])
    fc_rain = np.where(P2 >= 10, rng.random(N) < p["fc_pod"], rng.random(N) < p["fc_far"] * (P2 < 2))
    timer_mm = float(np.mean(kc * et0_clim[:N])) if et0_clim is not None else 0.0
    kc_prog = kc[np.clip(np.arange(N) + p.get("prog_shift", 0), 0, N - 1)]   # Kc curve the timer was programmed with
    bio = strategy in ("S3", "S4")
    g_bio = 1 + rng.normal(0, p["bio_gain_sd"]) if bio and p.get("bio_gain_sd", 0) > 0 else 1.0
    if bio and p.get("bio_gain_sd", 0) > 0:                                         # [EXT] one-sided gain, truncation
        if p.get("bio_gain_sign", 0) != 0:
            g_bio = 1 + p["bio_gain_sign"] * abs(g_bio - 1)
        g_bio = max(g_bio, p.get("bio_gain_min", 0.1))
    eps_prev = 0.0                                                                   # [EXT] AR(1) noise state
    h_bio = max(0.3, 1 + rng.normal(0, p["bio_het_sd"])) if bio and p.get("bio_het_sd", 0) > 0 else 1.0
    hist = []                                                   # (Dr, ETc, RAW) history for the lagged signal
    I_tr, Dr_tr, Ks_tr = np.zeros(N), np.zeros(N), np.zeros(N)
    TAW = taw_coef * zr[0]
    Dr = Dr0_frac * TAW
    tank = tank0
    last_irr = -99
    ET_c = np.zeros(N); ET_a = np.zeros(N)
    irr_net = irr_gross = pumped = DP = unmet = 0.0
    n_irr = 0
    queue, short_days = 0.0, 0
    for i in range(N):
        TAWn = taw_coef * zr[i]
        Dr = Dr * TAWn / TAW if TAW > 0 else Dr                 # root growth: same fractional depletion
        TAW = TAWn
        ETc = kc[i] * et0[i]
        pp = np.clip(c["p"] + 0.04 * (5 - ETc), 0.1, 0.8)
        RAW = pp * TAW
        st = stage[i]
        # ---------- irrigation decision (morning, before today's ET) ----------
        need = 0.0                                              # net depth requested (mm)
        if strategy == "S0":                                    # farmer: fixed interval & depth (gross 35 mm)
            interval = 4 if crop == "tomato" else 7
            rain_recent = P[max(0, i - interval):i].sum()
            if i - last_irr >= interval and rain_recent < 10:
                need = 35.0 * ea
        elif strategy == "S1":                                  # fixed solar timer: one daily run-time set at the
            if P[max(0, i - 1):i].sum() < 5:                    # season-mean climatological ETc, skip after rain
                need = timer_mm
        elif strategy == "S1b":                                 # expert-programmed timer: daily climatological ETc
            if P[max(0, i - 1):i].sum() < 5:
                need = kc_prog[i] * et0_clim[i]
        elif strategy == "SD":                                  # replace a fixed fraction of daily ETc (deficit-irrigation test)
            need = max(0.0, p.get("def_frac", 1.0) * ETc - (P[i] - RO[i]))
        elif strategy == "S2":                                  # soil-moisture threshold, refill to FC
            theta = site["fc"] - Dr / (1000 * zr[i])
            theta_m = theta + bias + rng.normal(0, p["sms_sd"])
            Dr_m = max(0.0, (site["fc"] - theta_m) * 1000 * zr[i])
            if Dr_m >= 0.8 * RAW:
                need = Dr_m
        elif strategy in ("S3", "S4"):
            # Plant biosensor (e.g. in-vivo bioristor / leaf-turgor / stem micro-tensiometer) reports a
            # plant water-status index PWSI = Dr/RAW integrated over the whole root zone (no point-scale
            # calibration bias), with multiplicative sensor noise. PWSI = 1 marks the onset of stress.
            hist.append((Dr, ETc, RAW))
            lag = int(p.get("bio_lag", 0))
            Dl, El, Rl = hist[max(0, len(hist) - 1 - lag)]
            pwsi_t = (Dl + El) / (Rl * h_bio)
            if p.get("bio_kappa", 1.0) != 1.0:
                pwsi_t = pwsi_t ** p["bio_kappa"]
            phi_ar = p.get("bio_ar_phi", 0.0)                                       # [EXT]
            e_new = rng.normal(0, p["bio_sd"])
            if phi_ar > 0:
                e_new = phi_ar * eps_prev + np.sqrt(1 - phi_ar ** 2) * e_new
                eps_prev = e_new
            pwsi_m = pwsi_t * g_bio * (1 + p.get("bio_drift", 0.0) * i) * (1 + e_new)
            if p.get("bio_add_sd", 0) > 0:                       # additive front-end (electronic) noise, PWSI units
                pwsi_m += rng.normal(0, p["bio_add_sd"])
            if p.get("adc_lsb", 0) > 0:                          # ADC quantisation over [0, adc_fs]
                pwsi_m = min(max(round(pwsi_m / p["adc_lsb"]), 0), round(p.get("adc_fs", 4.0) / p["adc_lsb"]) - 1) * p["adc_lsb"]
            thr = 0.85 if st in (1, 2) else (p.get("thr_ini", 1.25) if st == 0 else 1.25)   # stage thresholds (RDI in tolerant stages)
            RAW_e = RAW * (1 + rng.normal(0, 0.05))              # gateway estimate of RAW (soil map + Kc model)
            if p.get("ctrl_impl") is not None:                   # embedded-controller hook (software-in-the-loop)
                theta_m = site["fc"] - Dr / (1000 * zr[i]) + bias + rng.normal(0, p["sms_sd"]) if strategy == "S4" else 0.0
                nxt = cap[i + 1] if i + 1 < N else cap[i]
                need = p["ctrl_impl"](dict(s4=strategy == "S4", pwsi=pwsi_m, thr=thr, raw=RAW_e, nxt_m3=min(nxt, 1e6),
                                           tank_m3=tank, fc=bool(fc_rain[i]), stage=int(st), theta=theta_m, fcap=site["fc"],
                                           zr=zr[i], etc=ETc, A=A, ea=ea, bio_sd=p["bio_sd"],
                                           sms_sd=(p["sms_bias_sd"] ** 2 + p["sms_sd"] ** 2) ** 0.5))
                if p.get("ctrl_log") is not None:
                    p["ctrl_log"].append(need)
                trig = False
            Dr_bio = pwsi_m * RAW_e
            trig = pwsi_m >= thr if p.get("ctrl_impl") is None else False
            if strategy == "S4" and p.get("ctrl_impl") is None and p.get("fusion", "orig") == "fixed":   # [EXT]
                theta_m = site["fc"] - Dr / (1000 * zr[i]) + bias + rng.normal(0, p["sms_sd"])
                Dr_s = max(0.0, (site["fc"] - theta_m) * 1000 * zr[i]) + ETc
                v_b = (p["bio_sd"] ** 2 + 0.05 ** 2) * RAW_e ** 2                      # reading-independent
                v_s = ((p["sms_bias_sd"] ** 2 + p["sms_sd"] ** 2) ** 0.5 * 1000 * zr[i]) ** 2
                Dr_f = (Dr_bio * v_s + Dr_s * v_b) / (v_b + v_s)
                pw_f = Dr_f / RAW_e
                trig = pw_f >= thr
                nxt = cap[i + 1] if i + 1 < N else cap[i]
                if (not trig) and pw_f >= thr - 0.25 and nxt + tank < Dr_f / ea * mm2m3:
                    trig = True
                if trig and fc_rain[i] and st in (0, 3) and pw_f < thr + 0.2:
                    trig = False
                need = Dr_f if trig else 0.0
                trig = False                                                         # depth already set
            if strategy == "S4" and p.get("ctrl_impl") is None and p.get("fusion", "orig") == "orig":
                # solar-aware anticipation: if tomorrow's PV-pumpable volume is short, irrigate a day early
                nxt = cap[i + 1] if i + 1 < N else cap[i]
                if (not trig) and pwsi_m >= thr - 0.25 and nxt + tank < Dr_bio / ea * mm2m3:
                    trig = True
                # forecast skip in drought-tolerant stages when >=10 mm rain is predicted within 48 h
                if trig and fc_rain[i] and st in (0, 3) and pwsi_m < thr + 0.2:
                    trig = False
            if trig:
                if strategy == "S3":
                    need = Dr_bio
                else:                                            # inverse-variance fusion with soil sensor
                    theta_m = site["fc"] - Dr / (1000 * zr[i]) + bias + rng.normal(0, p["sms_sd"])
                    Dr_s = max(0.0, (site["fc"] - theta_m) * 1000 * zr[i]) + ETc
                    v_b = (p["bio_sd"] * Dr_bio) ** 2 + (0.05 * Dr_bio) ** 2 + 1e-6
                    v_s = ((p["sms_bias_sd"] ** 2 + p["sms_sd"] ** 2) ** 0.5 * 1000 * zr[i]) ** 2
                    need = (Dr_bio / v_b + Dr_s / v_s) / (1 / v_b + 1 / v_s)
        # ---------- delivery constrained by PV pumping + tank (multi-day queue) ----------
        gross = need / ea if need > 0 else 0.0
        if solar:
            if strategy in ("S2", "S3", "S4") and queue > 1.0:
                gross = 0.0                                     # an event is still being delivered
            queue += gross * mm2m3
            avail = tank + cap[i]
            deliv = min(queue, avail)
            queue -= deliv
            if queue > 1e-6:
                short_days += 1
            tank_new = min(p["tank_m3"], avail - deliv)
            pumped += deliv + tank_new - tank
            tank = tank_new
        else:
            deliv = gross * mm2m3
            pumped += deliv
        if deliv > 0:
            n_irr += 1; last_irr = i
        I_net = deliv / mm2m3 * ea
        irr_gross += deliv; irr_net += I_net * mm2m3
        # ---------- FAO-56 root-zone water balance ----------
        Ks = 1.0 if Dr <= RAW else max(0.0, (TAW - Dr) / ((1 - pp) * TAW))
        # use mid-day depletion after irrigation/rain inputs for Ks
        Dr_mid = max(Dr - (P[i] - RO[i]) - I_net, 0)
        Ks = 1.0 if Dr_mid <= RAW else max(0.0, (TAW - Dr_mid) / ((1 - pp) * TAW))
        ETa = Ks * ETc
        Dr_new = Dr - (P[i] - RO[i]) - I_net + ETa
        if Dr_new < 0:
            DP += -Dr_new * mm2m3; Dr_new = 0.0
        # application losses (1-ea) partly deep percolation (furrow) - accounted as non-beneficial
        Dr = min(Dr_new, TAW)
        if Dr == 0.0 and P[i] > 0:
            queue = 0.0                                         # rain refilled the root zone
        ET_c[i], ET_a[i] = ETc, ETa
        I_tr[i], Dr_tr[i], Ks_tr[i] = I_net, Dr, Ks
    # ---------- stage-wise yield (FAO-33 multiplicative) ----------
    yr = 1.0
    for s in range(4):
        m = stage == s
        r = ET_a[m].sum() / max(ET_c[m].sum(), 1e-9)
        yr *= max(0.0, 1 - c["Ky"][s] * (1 - r))
    Y = yr * c["Ym"] * p["area_ha"]                              # tonnes
    return dict(Y=Y, Yrel=yr, ETc=ET_c.sum(), ETa=ET_a.sum(), Irr_gross=irr_gross, Irr_net=irr_net,
                pumped=pumped, DP=DP + irr_gross * (1 - ea), unmet=queue, short_days=short_days, n_irr=n_irr,
                rain=P.sum(), Pe=(P - RO).sum(), tank=tank, Dr_end=Dr / max(TAW, 1e-9),
                **(dict(I_series=I_tr, Dr_series=Dr_tr, Ks_series=Ks_tr) if trace else {}))
 
 
# ----------------------------------------------------------------------------
# 6. Multi-year simulation for a site
# ----------------------------------------------------------------------------
def head(site, p, solar=True):
    return site["swl"] + p["drawdown"] + p["friction"] + (p["tank_h"] if solar else 0.0)
 
 
def prepare_site(key, p=DEFAULT, dT=0.0, dP=1.0, data_dir="data"):
    s = SITES[key]
    d, h = load_site(key, data_dir)
    if dT:
        d = d.copy(); d[["T2M_MAX", "T2M_MIN", "T2M", "T2MDEW"]] += dT
    et0, hg, Ra, rhmin = et0_pm(d, s["lat"], s["z"])
    w = pd.DataFrame({"ET0": et0, "HG": hg, "P": d["PRECTOTCORR"].values * dP, "u2": d["WS2M"].values,
                      "rhmin": rhmin, "Rs": d["Rs"].values, "Tmax": d["T2M_MAX"].values,
                      "Tmin": d["T2M_MIN"].values}, index=d.index)
    return s, d, h, w
 
 
def simulate_site(key, p=DEFAULT, strategies=STRATS, prep=None, years=range(2001, 2023), clim=None, trace=False):
    """clim: optional DOY climatology of ET0 used to programme the timers (default: from the simulated weather).
    p['prog_shift']: actual tomato planting is this many days later than the date the timers were programmed for."""
    s, d, h, w = prep if prep is not None else prepare_site(key, p)
    rng = np.random.default_rng(p["seed"])
    H = head(s, p)
    q, pdc, pin, _ = pv_pump_daily(h, d, s["lat"], p, H)
    q = q.reindex(w.index).fillna(0); pdc = pdc.reindex(w.index).fillna(0); pin = pin.reindex(w.index).fillna(0)
    # climatological ET0 by DOY (used by the timer strategy S1, which has no real-time information)
    if clim is None:
        clim = w["ET0"].groupby(w.index.dayofyear).mean().rolling(15, center=True, min_periods=1).mean()
    rows = []
    for st in strategies:
        for y in years:
            tank = 0.0
            for crop, doy in (("maize", s["mz_doy"]), ("tomato", s["tom_doy"])):
                start = pd.Timestamp(y, 1, 1) + pd.Timedelta(days=doy - 1 + (p.get("prog_shift", 0) if crop == "tomato" else 0))
                N = sum(CROPS[crop]["L"])
                ws = w.loc[start:start + pd.Timedelta(days=N + 3)]
                if len(ws) < N + 3:
                    continue
                ec = clim.reindex(ws.index.dayofyear).values
                Dr0 = 0.0 if crop == "tomato" else 0.3                # dry-season pre-irrigation to FC
                pp_ = p if crop == "tomato" else dict(p, prog_shift=0)
                r = simulate_season(st, crop, ws, q.loc[ws.index], s, pp_, rng, Dr0_frac=Dr0, tank0=tank, et0_clim=ec, trace=trace)
                if trace:
                    r["dates"] = ws.index[:N]
                if crop == "tomato":                                  # pre-irrigation water (to FC over 0.25 m)
                    pre = 0.5 * 1000 * (s["fc"] - s["wp"]) * 0.25 * p["area_ha"] * 10 / (p["ea_furrow"] if st == "S0" else p["ea_drip"])
                    r["Irr_gross"] += pre; r["pumped"] += pre
                tank = r["tank"]
                # energy accounting over the season window
                win = slice(start, start + pd.Timedelta(days=N - 1))
                Hs = head(s, p, solar=(st != "S0"))
                Ehyd = r["pumped"] * 1000 * 9.81 * Hs / 3.6e6                       # kWh hydraulic
                if st == "S0":
                    fuel = Ehyd * 3.6e6 / (p["petrol_eff"] * 32e6)                  # L petrol
                    Epv_av, Epv_used = 0.0, 0.0
                    pump_h = r["pumped"] / p["petrol_flow"]
                else:
                    fuel = 0.0
                    Epv_av = pdc.loc[win].sum()
                    # PV energy used is proportional to fraction of pumpable water actually pumped
                    frac = min(1.0, r["pumped"] / max(q.loc[win].sum(), 1e-9))
                    Epv_used = pin.loc[win].sum() * frac
                    pump_h = 0.0
                r.update(site=key, strategy=st, year=y, crop=crop, Ehyd=Ehyd, fuel=fuel,
                         Epv_av=Epv_av, Epv_used=Epv_used, pump_h=pump_h, H=Hs)
                rows.append(r)
    return pd.DataFrame(rows), q, pdc, w
 
 
# ----------------------------------------------------------------------------
# 7. Economics, emissions and WEF nexus index
# ----------------------------------------------------------------------------
ECON = dict(
    life=20, dr=0.12,
    pv_usd_wp=0.45, bos_usd_wp=0.30, pump_fix=450.0, pump_usd_kw=350.0, pump_life=10,
    tank=600.0, drip=900.0, drip_life=7, furrow_prep=150.0,
    petrol_pump=350.0, petrol_pump_life=4, petrol_price=0.80, petrol_om_per_l=0.05,
    sms_node=180.0, bio_node=320.0, gateway=150.0, sensor_life=4, iot_fee=36.0,
    om_solar_frac=0.015, labour_usd_h=0.6, ef_petrol=2.31, ef_pv_kwh=0.045,
    water_shadow=0.0, carbon_price=0.0,     # private analysis; social analysis uses 0.10 USD/m3 and 50 USD/tCO2
)
SOCIAL = dict(water_shadow=0.10, carbon_price=50.0)
 
 
def capex(strategy, p=DEFAULT, e=ECON):
    if strategy == "S0":
        return e["petrol_pump"] + e["furrow_prep"]
    strategy = "S1" if strategy == "S1b" else strategy
    c = p["kwp"] * 1000 * (e["pv_usd_wp"] + e["bos_usd_wp"]) + e["pump_fix"] + e["pump_usd_kw"] * p["kwp"] \
        + e["tank"] + e["drip"]
    if strategy == "S2":
        c += e["sms_node"] + e["gateway"]
    if strategy == "S3":
        c += e["bio_node"] + e["gateway"]
    if strategy == "S4":
        c += e["sms_node"] + e["bio_node"] + e["gateway"]
    return c
 
 
def annual_table(res):
    """Aggregate season rows into annual (both crops) per site/strategy/year."""
    g = res.groupby(["site", "strategy", "year"])
    a = g[["Irr_gross", "pumped", "DP", "unmet", "Ehyd", "fuel", "Epv_av", "Epv_used", "pump_h", "ETa", "ETc", "rain"]].sum()
    for crop in ("tomato", "maize"):
        sub = res[res.crop == crop].set_index(["site", "strategy", "year"])
        a[f"Y_{crop}"] = sub["Y"]; a[f"Yrel_{crop}"] = sub["Yrel"]; a[f"I_{crop}"] = sub["Irr_gross"]
    return a.reset_index()
 
 
def cashflows(ann, strategy, p=DEFAULT, e=ECON, price_mult=1.0, years_seq=None):
    """Annual net cash flows over project life (USD). ann: annual rows for one site & strategy."""
    life = e["life"]
    seq = ann.sort_values("year").reset_index(drop=True)
    if years_seq is None:
        years_seq = np.arange(life) % len(seq)
    cf = np.zeros(life + 1)
    cf[0] = -capex(strategy, p, e)
    for t in range(1, life + 1):
        r = seq.iloc[years_seq[t - 1]]
        rev = (r["Y_tomato"] * CROPS["tomato"]["price"] + r["Y_maize"] * CROPS["maize"]["price"]) * price_mult
        opex = (CROPS["tomato"]["opex_ha"] + CROPS["maize"]["opex_ha"]) * p["area_ha"]
        if strategy == "S0":
            opex += r["fuel"] * (e["petrol_price"] + e["petrol_om_per_l"]) + r["pump_h"] * e["labour_usd_h"] * 1.0
            if t % e["petrol_pump_life"] == 0 and t < life:
                opex += e["petrol_pump"]
            opex += 40.0                                   # furrow maintenance
        else:
            opex += e["om_solar_frac"] * capex("S1", p, e)
            if t % e["pump_life"] == 0 and t < life:
                opex += e["pump_fix"] + e["pump_usd_kw"] * p["kwp"]
            if t % e["drip_life"] == 0 and t < life:
                opex += e["drip"]
            if strategy in ("S2", "S3", "S4"):
                opex += e["iot_fee"]
                if t % e["sensor_life"] == 0 and t < life:
                    opex += {"S2": e["sms_node"], "S3": e["bio_node"], "S4": e["sms_node"] + e["bio_node"]}[strategy]
        co2 = r["fuel"] * e["ef_petrol"] if strategy == "S0" else r["Epv_used"] * e["ef_pv_kwh"]
        ext = e.get("water_shadow", 0.0) * r["pumped"] + e.get("carbon_price", 0.0) * co2 / 1000
        cf[t] = rev - opex - ext
    return cf
 
 
def npv(cf, dr):
    return float(np.sum(cf / (1 + dr) ** np.arange(len(cf))))
 
 
def irr(cf):
    lo, hi = -0.99, 5.0
    f = lambda r: np.sum(cf / (1 + r) ** np.arange(len(cf)))
    if f(lo) * f(hi) > 0:
        return np.nan
    for _ in range(200):
        mid = (lo + hi) / 2
        if f(lo) * f(mid) <= 0:
            hi = mid
        else:
            lo = mid
    return mid
 
 
def lcow(ann, strategy, p=DEFAULT, e=ECON):
    """Levelised cost of pumped irrigation water (USD/m3): water-supply costs only (no crop opex)."""
    life, dr = e["life"], e["dr"]
    seq = ann.sort_values("year").reset_index(drop=True)
    disc = (1 + dr) ** -np.arange(1, life + 1)
    cost = capex(strategy, p, e)
    vol = 0.0
    for t in range(1, life + 1):
        r = seq.iloc[(t - 1) % len(seq)]
        if strategy == "S0":
            c = r["fuel"] * (e["petrol_price"] + e["petrol_om_per_l"]) + r["pump_h"] * e["labour_usd_h"] + 40 \
                + (e["petrol_pump"] if t % e["petrol_pump_life"] == 0 and t < life else 0)
        else:
            c = e["om_solar_frac"] * capex("S1", p, e) + (e["pump_fix"] + e["pump_usd_kw"] * p["kwp"] if t % e["pump_life"] == 0 and t < life else 0) \
                + (e["drip"] if t % e["drip_life"] == 0 and t < life else 0)
            if strategy in ("S2", "S3", "S4"):
                c += e["iot_fee"] + ({"S2": e["sms_node"], "S3": e["bio_node"], "S4": e["sms_node"] + e["bio_node"]}[strategy]
                                     if t % e["sensor_life"] == 0 and t < life else 0)
        cost += c * disc[t - 1]
        vol += r["pumped"] * disc[t - 1]
    return cost / vol
 
 
def wefni(row, ref):
    """Water-Energy-Food Nexus Index (0-1), geometric mean of three normalised pillars.
    W: crop water productivity on gross irrigation + effective rain relative to reference;
    E: renewable-weighted energy productivity (food per primary energy) vs reference;
    F: relative yield (food security proxy)."""
    W = min(1.0, row["WP"] / ref["WP"])
    E = min(1.0, row["EP"] / ref["EP"])
    F = min(1.0, row["Yrel"])
    return (max(W, 1e-6) * max(E, 1e-6) * max(F, 1e-6)) ** (1 / 3), W, E, F
 
 
def design_kwp(key, p=DEFAULT, prep=None, step=0.1):
    """Conventional worst-month sizing: array (kWp) whose mean daily pump yield in the peak-demand
    15-day window of the dry-season tomato crop meets the mean gross drip requirement (FAO-56 ETc / Ea)."""
    s, d, h, w = prep if prep is not None else prepare_site(key, p)
    pu = dict(p, kwp=1.0)
    q1, _, _, _ = pv_pump_daily(h, d, s["lat"], pu, head(s, p))
    q1 = q1.reindex(w.index).fillna(0)
    N = sum(CROPS["tomato"]["L"])
    dem, sup = [], []
    for y in range(2001, 2023):
        st = pd.Timestamp(y, 1, 1) + pd.Timedelta(days=s["tom_doy"] - 1)
        ws = w.loc[st:st + pd.Timedelta(days=N - 1)]
        kc, _, _ = crop_curves("tomato", float(ws["u2"].mean()), float(ws["rhmin"].mean()))
        g = pd.Series(kc * ws["ET0"].values / p["ea_drip"] * p["area_ha"] * 10).rolling(15).mean()
        j = int(g.idxmax())
        dem.append(g.max()); sup.append(q1.loc[ws.index[j - 14:j + 1]].mean())
    k = np.mean(dem) / np.mean(sup)
    return float(np.ceil(k / step) * step), float(np.mean(dem)), float(np.mean(sup))
 