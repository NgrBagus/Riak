from datetime import datetime, timezone
import polars as pl

def add_metadata(df, info, spot_id, source_api):

    fetched_at = datetime.now(timezone.utc).isoformat()

    # TODO: use df.with_columns(...) to add spot_id, grid_lat, grid_lon, source_api and fetched_at
    df = df.with_columns(
                pl.lit(spot_id).alias("spot_id"),
                pl.lit(info['latitude']).alias("grid_lat"),
                pl.lit(info['longitude']).alias("grid_lon"),
                pl.lit(source_api).alias("source_api"),
                pl.lit(fetched_at).alias("fetched_at")
            )
    # TODO: return the new df
    return df