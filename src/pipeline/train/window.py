from datetime import timedelta

import numpy as np
import polars as pl


def make_windows(df: pl.DataFrame,
                 features: list[str],
                 target: str = "wave_height_actual",
                 openmeteo_col: str = "wave_height_previous_day1",
                 lookback: int = 24,
                 horizon: int = 24) -> dict[str, np.ndarray]:

    df = df.sort("timestamp_utc")

    # Feature matrix, shape (n, 17); nulls become NaN
    values = df.select(pl.col(features).cast(pl.Float64)).to_numpy()

    # Target, current wave height, Open-Meteo forecast and times
    y_all = df[target].cast(pl.Float64).to_numpy()
    wave_now = df["wave_height"].cast(pl.Float64).to_numpy()
    openmeteo_all = df[openmeteo_col].cast(pl.Float64).to_numpy()
    times = df["timestamp_utc"].to_list()

    # {time: row} lookup
    row_of = {t: i for i, t in enumerate(times)}

    X_list, y_list, persistence_list, openmeteo_list, target_times = [], [], [], [], []

    for i, t in enumerate(times):
        # The target hour must exist
        j = row_of.get(t + timedelta(hours=horizon))
        if j is None:
            continue

        # The first hour of the window must exist
        start = row_of.get(t - timedelta(hours=lookback - 1))
        if start is None:
            continue

        X = values[start : i + 1]

        # Skip if an hour inside the window is missing, or if X has NaN
        if X.shape[0] != lookback or np.isnan(X).any():
            continue

        y = y_all[j]
        if np.isnan(y):
            continue

        X_list.append(X)
        y_list.append(y)
        persistence_list.append(wave_now[i])
        openmeteo_list.append(openmeteo_all[j])
        target_times.append(times[j])

    if not X_list:
        return {
            "X": np.empty((0, lookback, len(features))),
            "y": np.empty(0),
            "persistence": np.empty(0),
            "openmeteo": np.empty(0),
            "target_time": np.empty(0, dtype=object),
        }

    return {
        "X": np.stack(X_list),  # (n_windows, 24, 17)
        "y": np.array(y_list),
        "persistence": np.array(persistence_list),
        "openmeteo": np.array(openmeteo_list),
        "target_time": np.array(target_times, dtype=object),
    }