"""Convert NASA POWER point CSVs (as downloaded from the POWER API / Data Access Viewer) into the
<site>_daily.csv / <site>_hourly_ghi.csv layout read by swis.load_site().

Inputs (data/nasa_power/): <key>_daily.csv  (T2M_MAX, T2M_MIN, RH2M, WS2M, ALLSKY_SFC_SW_DWN [MJ m-2 d-1], PRECTOTCORR)
                           <key>_hourly.csv (ALLSKY_SFC_SW_DWN [Wh m-2], T2M)
The daily mean T2M is the mean of the hourly T2M, and T2MDEW is derived from RH2M and T2M (Magnus inversion of
e_a = RH/100 * e_s(T2M)).
"""
import io
import os

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read_power_csv(path):
    """Read a NASA POWER point CSV (header block ending in -END HEADER-)."""
    text = open(path, encoding="utf-8", errors="replace").read()
    header, body = text.split("-END HEADER-", 1) if "-END HEADER-" in text else ("", text)
    body = body.split("\n", 1)[1] if "-END HEADER-" in text else body
    df = pd.read_csv(io.StringIO(body))
    df.columns = [c.strip().upper() for c in df.columns]
    return df, header

KEYS = {"kano": "Kano_NG", "tamale": "Tamale_GH", "makueni": "Makueni_KE"}


def main(src=os.path.join(ROOT, "data", "nasa_power"), dst=os.path.join(ROOT, "data", "bswis")):
    os.makedirs(dst, exist_ok=True)
    for k, site in KEYS.items():
        d, _ = _read_power_csv(os.path.join(src, f"{k}_daily.csv"))
        t = pd.to_datetime(d["YEAR"].astype(int).astype(str), format="%Y") + pd.to_timedelta(d["DOY"].astype(int) - 1, unit="D")
        h, _ = _read_power_csv(os.path.join(src, f"{k}_hourly.csv"))
        th = pd.to_datetime(dict(year=h["YEAR"], month=h["MO"], day=h["DY"], hour=h["HR"]))
        hs = pd.DataFrame({"ALLSKY_SFC_SW_DWN": h["ALLSKY_SFC_SW_DWN"].values, "T2M": h["T2M"].values}, index=th)
        t2m = hs["T2M"].resample("D").mean()
        out = pd.DataFrame(index=pd.DatetimeIndex(t, name="time"))
        out["T2M_MAX"] = d["T2M_MAX"].values
        out["T2M_MIN"] = d["T2M_MIN"].values
        out["T2M"] = t2m.reindex(out.index).values
        out["RH2M"] = d["RH2M"].values
        es = 0.6108 * np.exp(17.27 * out["T2M"] / (out["T2M"] + 237.3))
        ea = (out["RH2M"].clip(1, 100) / 100.0) * es
        x = np.log(ea / 0.6108)
        out["T2MDEW"] = 237.3 * x / (17.27 - x)
        out["WS2M"] = d["WS2M"].values
        out["PRECTOTCORR"] = d["PRECTOTCORR"].values
        out["ALLSKY_SFC_SW_DWN"] = d["ALLSKY_SFC_SW_DWN"].values / 0.0864      # MJ m-2 d-1 -> daily-mean W m-2
        out = out.replace(-999.0, np.nan)
        out.to_csv(os.path.join(dst, f"{site}_daily.csv"))
        hg = hs[["ALLSKY_SFC_SW_DWN"]].replace(-999.0, np.nan)
        hg.index.name = "time"
        hg.to_csv(os.path.join(dst, f"{site}_hourly_ghi.csv"))
        print(site, out.shape, "missing daily:", int(out.isna().sum().sum()), "missing hourly:", int(hg.isna().sum().sum()),
              "rain mm/yr %.0f" % (out["PRECTOTCORR"].sum() / 23), "GHI kWh/m2/d %.2f" % (out["ALLSKY_SFC_SW_DWN"].mean() * 24 / 1000))


if __name__ == "__main__":
    main()
