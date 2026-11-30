import polars as pl

def split_by_time(df: pl.DataFrame,
                  train: float = 0.7,
                  val: float = 0.1) -> tuple[pl.DataFrame, 
                  pl.DataFrame, 
                  pl.DataFrame]:

    df = df.sort("timestamp_utc")
    n = df.height

    train_end = int(n * train)
    val_end = int(n * (train + val))

    return df[:train_end], df[train_end:val_end], df[val_end:]