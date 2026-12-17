#!/usr/bin/env bash
# Download NASA POWER daily (AG) and hourly (RE) data for the three sites, 2001-2023.
set -euo pipefail
D="$(cd "$(dirname "$0")/.." && pwd)/data/nasa_power"; mkdir -p "$D"
API=https://power.larc.nasa.gov/api/temporal
declare -A LAT=([kano]=12.00 [tamale]=9.40 [makueni]=-1.80)
declare -A LON=([kano]=8.52 [tamale]=-0.85 [makueni]=37.62)
for s in kano tamale makueni; do
  curl -fsS "$API/daily/point?parameters=T2M_MAX,T2M_MIN,RH2M,WS2M,ALLSKY_SFC_SW_DWN,PRECTOTCORR&community=AG&longitude=${LON[$s]}&latitude=${LAT[$s]}&start=20010101&end=20231231&format=CSV" -o "$D/${s}_daily.csv"
  curl -fsS "$API/hourly/point?parameters=ALLSKY_SFC_SW_DWN,T2M&community=RE&longitude=${LON[$s]}&latitude=${LAT[$s]}&start=20010101&end=20231231&time-standard=LST&format=CSV" -o "$D/${s}_hourly.csv"
  echo "$s done"
done
