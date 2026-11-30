import sqlite3
from contextlib import closing
import polars as pl

from pipeline.extract.config import MARINE_VARS, WEATHER_VARS
from pipeline.load.db import DB_PATH

KEYS = ["spot_id", "timestamp_utc"]

def load_data(db_path: str = DB_PATH) -> pl.DataFrame:
    """Join marine and weather by spot and hour, sorted by time."""

    # Choose columns by name: both tables have grid_lat, fetched_at and the other metadata
    columns = (
        [f"m.{col}" for col in KEYS + MARINE_VARS]
        + ["m.quality_flag AS marine_quality_flag"]
        + [f"w.{col}" for col in WEATHER_VARS]
        + ["w.quality_flag AS weather_quality_flag"]
    )

    join_query = f"""
    SELECT {', '.join(columns)}
    FROM marine_hourly AS m
    INNER JOIN weather_hourly AS w USING (spot_id, timestamp_utc)
    """

    with closing(sqlite3.connect(db_path)) as conn:
        # Read every row before choosing types, since the old forecast starts empty.
        # The flags are usually all empty, so say they're text.
        df = pl.read_database(
            join_query, conn,
            infer_schema_length=None,
            schema_overrides={"marine_quality_flag": pl.String,
                              "weather_quality_flag": pl.String},
        )

    return df.with_columns(
        pl.col("timestamp_utc").str.to_datetime("%Y-%m-%dT%H:%M:%SZ", time_zone="UTC")
    ).sort(KEYS)


    