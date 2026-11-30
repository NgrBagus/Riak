import polars as pl
import requests
from datetime import datetime, timezone

from pipeline.extract.config import (
    MARINE_URL, MARINE_VARS, 
    WEATHER_URL, WEATHER_VARS,
    ULUWATU_LAT_LONG
)

def fetch_hourly(url, 
                 variables, 
                 start_date, 
                 end_date):

    # TODO: build params (same location settings as before, plus these arguments)
    params = {
        "latitude": ULUWATU_LAT_LONG[0],
        "longitude": ULUWATU_LAT_LONG[1],
        "hourly": ",".join(variables),
        "timezone": "GMT",
        "cell_selection": "sea",
        "start_date":start_date,
        "end_date":end_date,
    }

    # TODO: send the request with timeout=300 and raise an error if it fails
    response = requests.get(url, params=params, timeout=300)
    response.raise_for_status()

    # TODO: build the DataFrame and convert "time" to "timestamp_utc"
    data = response.json()
    df = pl.DataFrame(data["hourly"])
    info = {
                "latitude": data["latitude"],
                "longitude": data["longitude"],
                "utc_offset_seconds": data["utc_offset_seconds"],
            }

    # TODO: remove rows later than the current hour
    df = df.with_columns(
                pl.col("time").str.to_datetime("%Y-%m-%dT%H:%M", time_zone="UTC")
                              .alias("timestamp_utc")
            ).drop("time")
            
    now = datetime.now(timezone.utc)\
                  .replace(minute=0, second=0, microsecond=0)
    df = df.filter(pl.col("timestamp_utc") <= now)

    # TODO: return df and a dict with the grid latitude, longitude and utc_offset_seconds
    return df, info


if __name__ == "__main__":
    for url, variables in [(MARINE_URL, MARINE_VARS), (WEATHER_URL, WEATHER_VARS)]:
        df, info = fetch_hourly(url, variables, "2026-10-30", "2026-10-31")
        print(info)
        print(df.shape)
        print(df.null_count())