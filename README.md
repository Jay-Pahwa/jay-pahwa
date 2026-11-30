Jay Pahwa

jay.pahwa@mitwpu.edu.in

https://drive.google.com/file/d/1_neqNfBx80rm7yPKTYvF477n1XU-uJWC/view

Run: `python check.py <path_to_data_pack>`

---

# Ridgeline Weather Network Quality Checker

Automated data quality checker, coordinator health report, and engineering analysis for the Ridgeline Schools Weather Network.

## How to Run

1. **Install dependencies** (Python 3.10+):
   `pip install -r requirements.txt`

2. **Run the checker** by passing the path to any data pack folder (containing `stations.csv`, `data/`, and `gps/`):
   `python check.py <path_to_data_pack>`
   This writes `flags.csv` into the current working directory.

3. **Run the unit tests:**
   `pytest -v`

## What Each Check Does

* **NMEA GPS Metadata & Clock Audit (`audit_nmea`):** Validates NMEA 0183 checksums on `$GPRMC` sentences, flags coordinate mismatches (> 0.01°) against `stations.csv`, and detects persistent logger clock jumps (>= 15 min) relative to GPS UTC. Clocks are aligned in memory before cross-station checks.
* **Duplicate Blocks & Missing Gaps:** Flags blocks of duplicate timestamps (>= 6 rows) after clock alignment and continuous logging outages (> 1 hour).
* **Temperature Spikes & Flatlines:** Flags single-step sentinel errors (e.g., `-40 °C`, `+85 °C` deviating > 15 °C from a local rolling median) and stuck sensors frozen at an identical value for >= 3 hours.
* **Saturated / Stuck Relative Humidity:** Flags intervals where `rh_pct` exceeds 100% or remains pinned at 100% while neighboring stations are > 20% drier.
* **Pressure Step-Change (Uncalibrated Swap):** Uses first-difference anomalies (`station.diff() - neighbors.diff().median()`) and pairwise neighbor persistence to isolate true sensor offsets without false positives from elevation differences or station dropouts.
* **Wind Speed Scaling Drop:** Fits a 2-piece constant changepoint on daily `log(station / network_median)` ratios to catch persistent anemometer unit or pulse-constant mismatches.
* **Clogged Rain Funnel & Dump:** Detects isolated high-intensity dumps (>= 8 mm in 10 min while neighbors are dry) and traces back preceding missed storm days.
* **Daytime Radiative Warm Bias:** Fits a 2-piece changepoint on daily `(daytime - nighttime)` temperature residuals against neighbors to catch solar heating bias.
* **High-Altitude Real Outliers (`keep`):** Explicitly marks clean high-elevation stations (> 500 m above network median) as `keep` so physically real cold/low-pressure readings are not discarded.

## Repository Contents

| File / Folder | Description |
| :--- | :--- |
| `check.py` | Generalizable CLI checker that generates `flags.csv` |
| `flags.csv` | Generated output for the 6-week Ridgeline data pack (15 verified flags) |
| `report.html` | One-page A4 network health report for the coordinator |
| `DECISIONS.md` | Field dispatch plan, uncertainty analysis, AI error audit, scaling plan, and hand solar-noon calculation |
| `test_check.py` | `pytest` unit tests covering NMEA parsing and synthetic fault injection |
| `ai_logs/` | Complete unedited AI conversation logs |

## What I Did Not Get To

* **Automated `maintenance_log.md` parsing:** Volunteer notes were cross-referenced during verification, but the script does not parse free-text notes programmatically.
* **Clear-sky solar irradiance (`ghi_wm2`) & wind vane (`wind_dir_deg`) checks:** Did not implement clear-sky envelope shading checks or circular stuck-vane diagnostics.
* **Sea-level pressure & GPS altitude verification:** Did not add `$GPGGA` elevation verification against `stations.csv` or barometric sea-level normalization across stations.
* **Spatial kNN scaling:** Cross-station checks currently compare against all other stations in the pack rather than distance- and elevation-matched nearest neighbors.
'@ | Set-Content -Encoding utf8 README.md; git add README.md; git commit -m "Format README layout and repository table"; git push