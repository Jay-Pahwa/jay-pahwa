import pandas as pd
import numpy as np
from check import verify_nmea_checksum, parse_nmea_coord, run_checker


def test_nmea_checksum_valid_and_invalid():
    valid = "$GPRMC,000000.00,A,3953.6752,N,10533.8904,W,0.0,0.0,010325,,,A*42"
    corrupt = "$GPRMC,000000.00,A,3953.6752,N,10533.8904,W,0.0,0.0,010325,,,A*99"
    assert verify_nmea_checksum(valid) is True
    assert verify_nmea_checksum(corrupt) is False
    assert verify_nmea_checksum("garbage") is False


def test_nmea_coord_parsing():
    assert abs(parse_nmea_coord("3945.2400", "N") - 39.7540) < 1e-4
    assert abs(parse_nmea_coord("10508.7600", "W") - (-105.1460)) < 1e-4


def test_synthetic_pack_catches_spikes_flatline_and_gap(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "gps").mkdir()

    pd.DataFrame([
        {"station_id": "T01", "name": "Test 1", "lat": 40.0, "lon": -105.0, "elevation_m": 1500, "installed": "2024-01-01", "logger_interval_min": 10},
        {"station_id": "T02", "name": "Test 2", "lat": 40.1, "lon": -105.1, "elevation_m": 1520, "installed": "2024-01-01", "logger_interval_min": 10},
    ]).to_csv(tmp_path / "stations.csv", index=False)

    ts = pd.date_range("2025-05-01 00:00", periods=300, freq="10min")
    base = pd.DataFrame({
        "timestamp_utc": ts.strftime("%Y-%m-%d %H:%M"),
        "temp_c": np.round(10.0 + 5.0 * np.sin(np.arange(300) / 20.0), 1),
        "rh_pct": 50.0,
        "pressure_hpa": 840.0,
        "wind_kmh": 10.0,
        "wind_dir_deg": 180.0,
        "rain_mm": 0.0,
        "ghi_wm2": 0.0,
    })

    # T01: inject a -40C sentinel spike and a 4-hour flatline
    df1 = base.copy()
    df1.loc[50, "temp_c"] = -40.0
    df1.loc[100:125, "temp_c"] = 12.3
    df1.to_csv(tmp_path / "data" / "T01.csv", index=False)

    # T02: inject a 3-hour missing gap
    df2 = base.drop(index=range(150, 168)).copy()
    df2.to_csv(tmp_path / "data" / "T02.csv", index=False)

    flags = run_checker(str(tmp_path))
    issues = set(flags["issue"])
    assert "sensor sentinel spike" in issues
    assert "stuck temperature sensor" in issues
    assert "missing data gap" in issues
    assert list(flags.columns) == ["station_id", "channel", "start_utc", "end_utc", "issue", "action", "note"]