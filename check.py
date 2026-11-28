import sys
import os
from datetime import datetime
import pandas as pd
import numpy as np


def verify_nmea_checksum(sentence: str) -> bool:
    if "*" not in sentence or not sentence.startswith("$"):
        return False
    body, csum = sentence[1:].split("*", 1)
    calc = 0
    for ch in body:
        calc ^= ord(ch)
    try:
        return calc == int(csum[:2], 16)
    except ValueError:
        return False


def parse_nmea_coord(val: str, hemi: str) -> float:
    if not val:
        return np.nan
    dot = val.index(".")
    deg = int(val[: dot - 2])
    mins = float(val[dot - 2 :])
    dec = deg + mins / 60.0
    return -dec if hemi in ("S", "W") else dec


def audit_nmea(nmea_path: str, st_lat: float, st_lon: float):
    """Returns metadata_flag (or None) and clock_jumps list."""
    lats, lons, clock_jumps = [], [], []
    prev_off_min = None

    if not os.path.exists(nmea_path):
        return None, []

    with open(nmea_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or "," not in line:
                continue
            ts_str, sent = line.split(",", 1)
            if not verify_nmea_checksum(sent):
                continue
            parts = sent.split("*")[0].split(",")
            if parts[0] == "$GPRMC" and len(parts) >= 10 and parts[2] == "A":
                lats.append(parse_nmea_coord(parts[3], parts[4]))
                lons.append(parse_nmea_coord(parts[5], parts[6]))
                try:
                    t_str = parts[1].split(".")[0]
                    d_str = parts[9]
                    gps_dt = datetime.strptime(d_str + t_str, "%d%m%y%H%M%S")
                    log_dt = datetime.strptime(ts_str, "%Y-%m-%d %H:%M:%S")
                    off_min = round((log_dt - gps_dt).total_seconds() / 60.0)
                    if prev_off_min is not None and abs(off_min - prev_off_min) >= 15:
                        clock_jumps.append((log_dt, gps_dt, prev_off_min, off_min))
                    prev_off_min = off_min
                except ValueError:
                    continue

    meta_issue = None
    if lats and lons:
        med_lat, med_lon = float(np.median(lats)), float(np.median(lons))
        if abs(med_lat - st_lat) > 0.01 or abs(med_lon - st_lon) > 0.01:
            meta_issue = (med_lat, med_lon)

    return meta_issue, clock_jumps


def fmt_ts(ts) -> str:
    return pd.Timestamp(ts).strftime("%Y-%m-%d %H:%M")


def run_checker(pack_dir: str) -> pd.DataFrame:
    stations = pd.read_csv(os.path.join(pack_dir, "stations.csv"))
    flags = []
    cleaned_dfs = {}

    # --- PASS 1: Per-station NMEA, structural, and single-channel checks ---
    for _, row in stations.iterrows():
        sid = row["station_id"]
        csv_path = os.path.join(pack_dir, "data", f"{sid}.csv")
        nmea_path = os.path.join(pack_dir, "gps", f"{sid}.nmea")
        df = pd.read_csv(csv_path)
        ts_raw = pd.to_datetime(df["timestamp_utc"])

        # 1. NMEA metadata & clock check
        meta_issue, clock_jumps = audit_nmea(nmea_path, row["lat"], row["lon"])
        if meta_issue:
            med_lat, med_lon = meta_issue
            flags.append({
                "station_id": sid,
                "channel": "metadata",
                "start_utc": fmt_ts(ts_raw.min()),
                "end_utc": fmt_ts(ts_raw.max()),
                "issue": "station coordinates mismatch GPS",
                "action": "correct",
                "note": f"GPS median fix is ({med_lat:.4f}, {med_lon:.4f}) vs stations.csv ({row['lat']:.4f}, {row['lon']:.4f}); update stations.csv to GPS coordinates.",
            })

        # Align clock in memory if a persistent clock jump occurred
        df_clean = df.copy()
        df_clean["ts"] = ts_raw
        if clock_jumps:
            _, gps_dt, old_off, new_off = clock_jumps[0]
            delta_min = new_off - old_off
            diffs = df_clean["ts"].diff()
            jump_idx = diffs[diffs < pd.Timedelta(0)].index
            if len(jump_idx) > 0:
                j = jump_idx[0]
                df_clean.loc[j:, "ts"] = df_clean.loc[j:, "ts"] - pd.Timedelta(minutes=delta_min)
                flags.append({
                    "station_id": sid,
                    "channel": "all",
                    "start_utc": fmt_ts(df_clean.loc[j, "ts"]),
                    "end_utc": fmt_ts(df_clean["ts"].max()),
                    "issue": f"logger clock shifted {delta_min:+.0f} min",
                    "action": "correct",
                    "note": f"NMEA GPS shows logger clock jumped from {old_off} to {new_off} min vs UTC; shift timestamps by {-delta_min:+.0f} min from row {j} onward.",
                })

        # 2. Duplicate timestamp blocks (after clock alignment)
        dup_mask = df_clean["ts"].duplicated(keep="first")
        if dup_mask.sum() >= 6:
            dup_ts = df_clean.loc[dup_mask, "ts"]
            flags.append({
                "station_id": sid,
                "channel": "all",
                "start_utc": fmt_ts(dup_ts.min()),
                "end_utc": fmt_ts(dup_ts.max()),
                "issue": "duplicate timestamps appended",
                "action": "correct",
                "note": f"Found {int(dup_mask.sum())} duplicate 10-minute records; deduplicate by keeping first occurrence per timestamp.",
            })
            df_clean = df_clean[~dup_mask].copy()

        df_clean = df_clean.sort_values("ts").set_index("ts")

        # 3. Missing data gaps (> 1 hour)
        diffs = df_clean.index.to_series().diff()
        for t_end, delta in diffs[diffs > pd.Timedelta(hours=1)].items():
            t_start = t_end - delta + pd.Timedelta(minutes=10)
            flags.append({
                "station_id": sid,
                "channel": "all",
                "start_utc": fmt_ts(t_start),
                "end_utc": fmt_ts(t_end - pd.Timedelta(minutes=10)),
                "issue": "missing data gap",
                "action": "exclude",
                "note": f"Continuous logging outage of {delta - pd.Timedelta(minutes=10)} with no records in CSV or GPS.",
            })

        # 4. Single-channel impossible temperature spikes (-40 / +85 sentinels)
        t_series = df_clean["temp_c"]
        t_diff = (t_series - t_series.rolling(5, center=True, min_periods=3).median()).abs()
        spikes = t_series[(t_diff > 15.0) & ((t_series <= -35.0) | (t_series >= 60.0))]
        for ts_sp, val in spikes.items():
            flags.append({
                "station_id": sid,
                "channel": "temp_c",
                "start_utc": fmt_ts(ts_sp),
                "end_utc": fmt_ts(ts_sp),
                "issue": "sensor sentinel spike",
                "action": "exclude",
                "note": f"Single-interval impossible temperature reading of {val:.1f} C (classic sensor bus error sentinel).",
            })

        # 5. Stuck / flatlined temperature sensor (>= 18 steps = 3 hours)
        neq = (t_series != t_series.shift()).cumsum()
        runs = t_series.groupby(neq).agg(["count", "first", lambda x: x.index[0], lambda x: x.index[-1]])
        runs.columns = ["count", "val", "start", "end"]
        for _, r in runs[runs["count"] >= 18].iterrows():
            flags.append({
                "station_id": sid,
                "channel": "temp_c",
                "start_utc": fmt_ts(r["start"]),
                "end_utc": fmt_ts(r["end"]),
                "issue": "stuck temperature sensor",
                "action": "exclude",
                "note": f"Temperature frozen at exactly {r['val']:.1f} C for {int(r['count'])} consecutive intervals ({r['count']/6:.1f} hours).",
            })

        cleaned_dfs[sid] = df_clean

    # --- PASS 2: Cross-station physics checks ---
    all_sids = list(cleaned_dfs.keys())
    temp_mat = pd.concat({s: cleaned_dfs[s]["temp_c"].where(cleaned_dfs[s]["temp_c"].between(-35, 55)) for s in all_sids}, axis=1)
    rh_mat = pd.concat({s: cleaned_dfs[s]["rh_pct"] for s in all_sids}, axis=1)
    pres_mat = pd.concat({s: cleaned_dfs[s]["pressure_hpa"] for s in all_sids}, axis=1)
    wind_mat = pd.concat({s: cleaned_dfs[s]["wind_kmh"] for s in all_sids}, axis=1)
    rain_mat = pd.concat({s: cleaned_dfs[s]["rain_mm"] for s in all_sids}, axis=1)
    ghi_mat = pd.concat({s: cleaned_dfs[s]["ghi_wm2"] for s in all_sids}, axis=1)

    for sid in all_sids:
        others = [s for s in all_sids if s != sid]

        # 6. Saturated / stuck RH > 100% or pinned >= 100% when network is dry
        rh_s = rh_mat[sid]
        rh_med = rh_mat[others].median(axis=1)
        bad_rh = (rh_s > 100.0) | ((rh_s >= 100.0) & ((rh_s - rh_med) > 20.0))
        if bad_rh.sum() >= 18:
            idx = bad_rh[bad_rh].index
            flags.append({
                "station_id": sid,
                "channel": "rh_pct",
                "start_utc": fmt_ts(idx[0]),
                "end_utc": fmt_ts(idx[-1]),
                "issue": "saturated stuck humidity sensor",
                "action": "exclude",
                "note": f"RH pinned at 100-105% (max {rh_s.loc[idx].max():.0f}%) while neighboring stations averaged {rh_med.loc[idx].median():.0f}%.",
            })

        # 7. Pressure step-change (elevation- & dropout-invariant diff-of-diffs)
        step_anom = pres_mat[sid].diff() - pres_mat[others].diff().median(axis=1)
        for ts_step, jump in step_anom[step_anom.abs() >= 3.0].items():
            deltas = []
            for o in others:
                d_pre = (pres_mat[sid] - pres_mat[o]).loc[ts_step - pd.Timedelta(hours=24) : ts_step - pd.Timedelta(minutes=10)].median()
                d_post = (pres_mat[sid] - pres_mat[o]).loc[ts_step : ts_step + pd.Timedelta(hours=24)].median()
                if pd.notna(d_pre) and pd.notna(d_post):
                    deltas.append(d_post - d_pre)
            if deltas and abs(np.median(deltas)) >= 3.0:
                offset = float(np.median(deltas))
                flags.append({
                    "station_id": sid,
                    "channel": "pressure_hpa",
                    "start_utc": fmt_ts(ts_step),
                    "end_utc": fmt_ts(pres_mat[sid].dropna().index[-1]),
                    "issue": f"uncalibrated pressure offset ({offset:+.1f} hPa)",
                    "action": "correct",
                    "note": f"Persistent {offset:+.1f} hPa step vs pairwise neighbor differences starting {fmt_ts(ts_step)}; subtract {offset:+.1f} hPa onward.",
                })
                break

        # 8. Wind speed scaling / unit drop (2-piece SSE changepoint on log ratio)
        w_med = wind_mat[others].median(axis=1)
        w_ratio = (wind_mat[sid] / w_med.where(w_med >= 2.0)).dropna()
        daily_w = w_ratio.resample("D").median().dropna()
        if len(daily_w) >= 12:
            vals = np.log(daily_w.clip(lower=0.05).values)
            best_sse, best_idx = np.inf, None
            for i in range(5, len(vals) - 5):
                m1, m2 = vals[:i].mean(), vals[i:].mean()
                sse = ((vals[:i] - m1) ** 2).sum() + ((vals[i:] - m2) ** 2).sum()
                if sse < best_sse:
                    best_sse, best_idx = sse, i
            pre_r = float(np.exp(vals[:best_idx].mean()))
            post_r = float(np.exp(vals[best_idx:].mean()))
            factor = pre_r / post_r
            if factor >= 2.2:
                split_day = daily_w.index[best_idx]
                sub = w_ratio.loc[split_day - pd.Timedelta(days=1) : split_day + pd.Timedelta(days=1)]
                roll = sub.rolling(6, min_periods=3).median()
                hits = roll[roll < pre_r * 0.45]
                t_start = hits.index[0] if len(hits) > 0 else split_day
                flags.append({
                    "station_id": sid,
                    "channel": "wind_kmh",
                    "start_utc": fmt_ts(t_start),
                    "end_utc": fmt_ts(wind_mat[sid].dropna().index[-1]),
                    "issue": "anemometer scaling error",
                    "action": "correct",
                    "note": f"Wind speed ratio vs network drops from {pre_r:.2f} to {post_r:.2f} (factor ~{factor:.2f}x, consistent with m/s vs km/h); multiply by 3.6 if confirmed m/s.",
                })

        # 9. Clogged rain funnel + sudden cleaning dump
        r_s = rain_mat[sid]
        r_med = rain_mat[others].median(axis=1)
        dumps = r_s[(r_s >= 8.0) & (r_med < 1.0)]
        if len(dumps) > 0:
            dump_end = dumps.index[-1]
            r_daily_s = r_s.resample("D").sum()
            r_daily_m = r_med.resample("D").sum()
            clogged_days = r_daily_s[(r_daily_s == 0) & (r_daily_m >= 2.0) & (r_daily_s.index < dump_end)]
            clog_start = clogged_days.index[0] if len(clogged_days) > 0 else dumps.index[0]
            flags.append({
                "station_id": sid,
                "channel": "rain_mm",
                "start_utc": fmt_ts(clog_start),
                "end_utc": fmt_ts(dump_end),
                "issue": "clogged rain gauge and dump",
                "action": "exclude",
                "note": f"Recorded 0.0 mm during network rainstorms followed by {dumps.sum():.1f} mm sudden dump when cleared at {fmt_ts(dumps.index[0])}.",
            })

        # 10. Daytime radiative warm bias (2-piece SSE on daytime-minus-nighttime residual)
        t_res = temp_mat[sid] - temp_mat[others].median(axis=1)
        day_m = t_res[ghi_mat[sid] > 400].resample("D").mean()
        night_m = t_res[ghi_mat[sid] == 0].resample("D").mean()
        diurnal_anom = (day_m - night_m).dropna()
        if len(diurnal_anom) >= 20:
            vals = diurnal_anom.values
            best_sse, best_idx = np.inf, None
            for i in range(7, len(vals) - 7):
                m1, m2 = vals[:i].mean(), vals[i:].mean()
                sse = ((vals[:i] - m1) ** 2).sum() + ((vals[i:] - m2) ** 2).sum()
                if sse < best_sse:
                    best_sse, best_idx = sse, i
            shift = float(vals[best_idx:].mean() - vals[:best_idx].mean())
            if shift >= 2.0:
                best_date = diurnal_anom.index[best_idx]
                flags.append({
                    "station_id": sid,
                    "channel": "temp_c",
                    "start_utc": fmt_ts(best_date),
                    "end_utc": fmt_ts(temp_mat[sid].dropna().index[-1]),
                    "issue": "daytime radiative warm bias",
                    "action": "exclude",
                    "note": f"Daytime (GHI>400) minus nighttime temp residual shifted +{shift:.1f} C after {best_date.strftime('%Y-%m-%d')}, indicating radiative heating bias.",
                })

    # 11. Flag clean high-altitude / extreme-but-real stations as 'keep'
    flagged_sids = {f["station_id"] for f in flags}
    med_elev = stations["elevation_m"].median()
    for _, row in stations.iterrows():
        sid = row["station_id"]
        if sid not in flagged_sids and (row["elevation_m"] - med_elev) > 500:
            df_c = cleaned_dfs[sid]
            flags.append({
                "station_id": sid,
                "channel": "all",
                "start_utc": fmt_ts(df_c.index.min()),
                "end_utc": fmt_ts(df_c.index.max()),
                "issue": "high-altitude climate outlier (real)",
                "action": "keep",
                "note": f"Station is at {int(row['elevation_m'])} m ({int(row['elevation_m'] - med_elev)} m above network median); colder temps and lower pressure are physically real.",
            })

    out = pd.DataFrame(flags, columns=["station_id", "channel", "start_utc", "end_utc", "issue", "action", "note"])
    return out.sort_values(["station_id", "start_utc", "channel"]).reset_index(drop=True)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python check.py <data_pack_folder>")
        sys.exit(1)
    pack_folder = sys.argv[1]
    result = run_checker(pack_folder)
    result.to_csv("flags.csv", index=False)
    print(f"Wrote {len(result)} flags to flags.csv")