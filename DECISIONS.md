# Engineering Decisions

## 1. The Visit

If the volunteer technician has one hour at one station next week, I would send them to **S06 (South Hills Fire Station)**[cite: 8, 12].

**What to check first and exact steps (60 minutes):**
1. **Check the logger clock and GPS sync settings first (10 min):** Verify that the display clock is running on Mountain Daylight Time (UTC-6) instead of UTC after the March 24 battery swap, and check why the logger did not automatically pull time from its GPS receiver (which is still logging valid UTC sentences every hour)[cite: 12, 19].
2. **Set clock to UTC and enable GPS auto-sync (15 min):** Reset the logger clock to UTC, turn on automatic GPS time synchronization, and run one manual reboot to confirm the clock stays on UTC across power loss.
3. **Inspect battery and solar charging (20 min):** Check battery terminal voltage and solar panel charging current so another cloudy stretch does not flatten the battery and trigger a repeat reset[cite: 12].
4. **Confirm live transmission (15 min):** Wait for the next 10-minute logging interval and verify on the server that the incoming row arrives with the right UTC timestamp.

**Why S06 and not the second-best station (S07):**
S06's 6-hour clock shift corrupts **all 7 channels** every 10 minutes, and fixing it requires zero spare hardware—just a configuration change. The runner-up, **S07 (Riverbend Farm)**, only has a scaling issue on **1 channel** (`wind_kmh`)[cite: 12]. Before spending a field visit on S07, the coordinator can simply ask the local volunteer to read the model number off the spare anemometer box to confirm whether it outputs m/s instead of km/h.

---

## 2. My Least Certain Call

My least certain flag in `flags.csv` is **`S07` `wind_kmh` (`action = correct`)** from `2025-03-26 16:10` onward[cite: 7, 8].

* **Evidence for `correct` (scaling by 3.6):** Immediately after the volunteer installed a different-brand spare anemometer on March 26, S07's wind speed dropped from a `0.96` median ratio against neighboring stations down to `0.25` (a `~3.76x` drop)[cite: 12]. That ratio is very close to `3.6` (the exact conversion from m/s to km/h), suggesting the replacement sensor outputs m/s while the logger expects km/h.
* **Evidence for `exclude`:** The maintenance log notes the replacement was a "different brand" plugged into the same port[cite: 12]. Different cup anemometers use different pulse-per-revolution constants, so the true multiplier could be `3.4` or `4.0` rather than an exact `3.6` unit mismatch.
* **Single piece of information that would settle it:** The model number or datasheet of the spare anemometer (specifically its wind-speed pulse calibration factor).

---

## 3. Where the AI Was Wrong

When building `check.py`, the first version of the cross-station pressure check compared each station's raw  pressure directly against the median of the other stations[cite: 8]:

> `p_diff = (pres_mat[sid] - pres_mat[others].median(axis=1)).dropna()`

**How I noticed:** When I ran that first script and inspected `flags.csv`, it generated **6 false-positive pressure offset flags** (`S01`, `S03`, `S04`, `S05`, `S06`, and `S07`),
 all triggered on March 16 and March 21. Because these stations sit at very different mountain elevations (`1,437 m` to `2,913 m`), when `S08` went offline on March 16 and `S02` jumped on March 21, the raw network median shifted by ~5 hPa and made healthy stations look like they had stepped. 
I fixed this by switching to **first differences** (comparing 10-minute pressure changes against neighbors' 10-minute changes) and verifying persistence via pairwise station differences, which eliminated all 6 false positives and isolated only `S02`.

---

## 4. Next Year (500 Stations Unattended)

* **What I would change:** Replace all-pairs network comparisons ($O(N^2)$) with **spatial $k$-nearest-neighbor (kNN) baselines** matched by distance and elevation band, convert station pressure to sea-level pressure before comparing neighbors, and add stateful alert tracking (so an ongoing fault triggers one open ticket rather than repeated alerts every 10 minutes)[cite: 8].
* **What I would drop:** Manual review of every individual flag and free-text maintenance notebooks[cite: 8]. At 500 stations, volunteers should log maintenance via structured tags (`battery_swap`, `sensor_replaced`, `funnel_cleaned`) that feed directly into the checker.
* **What I would refuse to automate:** Silently overwriting or applying permanent mathematical corrections (like `+6.6 hPa` or `x3.6`) to archived climate records without human sign-off, and automatically dispatching a field technician before a coordinator verifies whether an anomaly is a real local weather event or a remote configuration issue[cite: 8].

---

## 5. By Hand: Solar Noon at S04 on 20 March 2025

From `stations.csv`, station **S04** is at longitude **`-105.146°`** (`105.146° W`).

1. Earth rotates `360°` in `24 hours`, which is **`15°` per hour** (`4 minutes` per degree of longitude).
2. Mean solar noon at the Prime Meridian (`0°`) is `12:00 UTC`. Moving west adds time:
   `105.146° / 15° per hour = 7.0097 hours` = **`7 hours 0.6 minutes`** after `12:00 UTC` = **`19:01 UTC`**.
3. On **20 March** (the vernal equinox), the Equation of Time is roughly **`-7.5 minutes`** (the real sun runs ~7.5 minutes behind mean solar time), shifting true solar noon to **`~19:08 UTC`**.

**Why this is useful here:** Comparing theoretical solar noon UTC against the actual daily peak of the sunlight sensor (`ghi_wm2`) lets us verify whether a station's logger clock is set to UTC or shifted to local time, even when the GPS receiver is broken or has no satellite fix[cite: 8].