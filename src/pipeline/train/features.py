import math

import polars as pl

# Directions in degrees. Each one becomes _sin and _cos, then the angle is dropped.
ANGLE_COLUMNS = ['swell_wave_direction',
                 'wind_wave_direction',
                 'wind_direction_10m']

# The 17 model inputs per hour, in a fixed order.
# Windows, training and the exported features.json all use this list,
# and the app must build its input in the same order.
FEATURES = [
    # Marine (11)
    'wave_height', 'swell_wave_height', 'swell_wave_period',
    'swell_wave_direction_sin', 'swell_wave_direction_cos',
    'sea_level_height_msl', 'wave_period',
    'wind_wave_height', 'wind_wave_period',
    'wind_wave_direction_sin', 'wind_wave_direction_cos',
    # Wind (4)
    'wind_speed_10m', 'wind_gusts_10m',
    'wind_direction_10m_sin', 'wind_direction_10m_cos',
    # Time of year (2)
    'day_sin', 'day_cos',
]


def add_target_copy(df: pl.DataFrame) -> pl.DataFrame:
    """Copy wave_height before anything is filled, so y is always a real value."""
    return df.with_columns(pl.col('wave_height').alias('wave_height_actual'))


def add_sin_cos(df: pl.DataFrame) -> pl.DataFrame:
    """Turn directions and the day of year into sin/cos, so 359 and 1 end up close together."""
    for col in ANGLE_COLUMNS:
        df = df.with_columns(
            pl.col(col).radians().sin().alias(f'{col}_sin'),
            pl.col(col).radians().cos().alias(f'{col}_cos'),
        )

    # One full circle (2 pi) per year, so 31 Dec and 1 Jan are next to each other
    day = 2 * math.pi * pl.col('timestamp_utc').dt.ordinal_day() / 365.25
    df = df.with_columns(
        day.sin().alias('day_sin'),
        day.cos().alias('day_cos'),
    )

    # The raw angles aren't model inputs anymore
    return df.drop(ANGLE_COLUMNS)


def fill_short_gaps(df: pl.DataFrame,
                    columns: list[str],
                    max_gap: int = 3) -> pl.DataFrame:
    """Interpolate gaps of max_gap hours or less. Longer gaps stay empty."""
    for col in columns:
        # rle_id numbers each run of empty or filled values,
        # and the length of the run tells us how long each gap is
        run_len = pl.len().over(pl.col(col).is_null().rle_id())

        df = df.with_columns(
            pl.when(pl.col(col).is_null() & (run_len > max_gap))
              .then(None)
              .otherwise(pl.col(col).interpolate())
              .alias(col)
        )

    return df
