from datetime import timedelta, datetime

import polars as pl

RANGES = {
    "wave_height": (0, 15),
    "swell_wave_height": (0, 15),
    "wind_wave_height": (0, 15),
    "wave_height_previous_day1": (0, 15),
    "wave_period": (0, 25),
    "swell_wave_period": (0, 25),
    "wind_wave_period": (0, 25),
    "swell_wave_direction": (0, 360),
    "wind_wave_direction": (0, 360),
    "wind_direction_10m": (0, 360),
    "wind_direction_10m_previous_day1": (0, 360),
    "wind_speed_10m": (0, 150),
    "wind_gusts_10m": (0, 150),
    "wind_speed_10m_previous_day1": (0, 150),
}

GRID_TOLERANCE = 0.001

def check_batch(df, info, 
                expected_lat, 
                expected_lon, 
                core_columns,
                expected_first: datetime | None = None,
                expected_last: datetime | None = None):
    """Checks 1 to 4. Returns a list of problems, which is empty if the batch is good."""
    problems = []

    # 1: utc_offset_seconds must be 0
    if info["utc_offset_seconds"] != 0:
        problems.append(f"utc_offset_seconds is {info['utc_offset_seconds']}, expected 0")

    # 2: the row count must match the expected hours, with no duplicate timestamps
    if df.height == 0:
        problems.append("batch has no rows")
    else:
        if df["timestamp_utc"].n_unique() != df.height:
            problems.append("batch has duplicate timestamps")

        first = df["timestamp_utc"].min()
        last = df["timestamp_utc"].max()
        expected_rows = int((last - first) / timedelta(hours=1)) + 1
        if df.height != expected_rows:
            problems.append(f"batch has {df.height} rows, expected {expected_rows}")

        # The count check can't see hours missing from the start or end, so compare those too
        if expected_first is not None and first != expected_first:
            problems.append(f"first hour is {first}, expected {expected_first}")
        if expected_last is not None and last != expected_last:
            problems.append(f"last hour is {last}, expected {expected_last}")

    # 3: grid lat and lon must match the expected point, within GRID_TOLERANCE
    if abs(info["latitude"] - expected_lat) > GRID_TOLERANCE:
        problems.append(f"grid latitude is {info['latitude']}, expected {expected_lat}")
    if abs(info["longitude"] - expected_lon) > GRID_TOLERANCE:
        problems.append(f"grid longitude is {info['longitude']}, expected {expected_lon}")

    # 4: no core column can be 100% null
    for col in core_columns:
        if col not in df.columns:
            problems.append(f"{col} is missing")
        elif df.height > 0 and df[col].is_null().all():
            problems.append(f"{col} is 100% null")

    return problems

def apply_ranges(df):
    """Check 5. Replaces bad values with null and records them in quality_flag."""
    columns = [col for col in RANGES if col in df.columns]

    # A value is bad if it exists and is outside its range. Null values stay unflagged.
    bad = {
        col: pl.col(col).is_not_null() & ~pl.col(col).is_between(*RANGES[col])
        for col in columns
    }

    # quality_flag lists the bad columns in each row, such as "wave_height,wind_gusts_10m"
    flags = [pl.when(bad[col]).then(pl.lit(col)) for col in columns]
    if flags:
        quality_flag = pl.concat_str(flags, separator=",", ignore_nulls=True)
        quality_flag = pl.when(quality_flag != "").then(quality_flag)
    else:
        quality_flag = pl.lit(None, dtype=pl.String)

    return df.with_columns(
        *[pl.when(bad[col]).then(None).otherwise(pl.col(col)).alias(col) for col in columns],
        quality_flag.alias("quality_flag"),
    )
