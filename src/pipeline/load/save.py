import sqlite3

import polars as pl

# DB_PATH and the allowed table names live in db.py, so they're only written once.
# SQL can't take a table name as a "?" value, so the name goes into the SQL text,
# and this list makes sure nothing else ever gets there.
from pipeline.load.db import ALLOWED_TABLES as TABLES, DB_PATH

# Together, these two columns identify one row: one spot at one hour
KEY_COLUMNS = ("spot_id", "timestamp_utc")


def insert_data(df: pl.DataFrame,
                table: str,
                db_path: str = DB_PATH) -> int:
    """Insert new hours and update hours that are already saved. Returns the number of rows sent."""

    # Stop early if the table name isn't one of ours
    if table not in TABLES:
        raise ValueError(f"unknown table: {table}")

    # SQLite has no date type, so store the time as text.
    # One fixed format keeps the text sorting in time order, so MAX(timestamp_utc) finds the latest hour.
    df = df.with_columns(pl.col("timestamp_utc")
                            .dt.strftime("%Y-%m-%dT%H:%M:%SZ"))

    # Build the SQL from the DataFrame's own column names,
    # so the columns always line up with the values
    columns = df.columns

    # One "?" per column, e.g. "?, ?, ?"
    placeholders = ", ".join("?" for _ in columns)

    # If the hour is already saved, replace every column except the key.
    # "excluded" means the new row that was just sent.
    updates = ", ".join(
        f"{col} = excluded.{col}"
        for col in columns
        if col not in KEY_COLUMNS
    )

    sql = (
        f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({placeholders}) "
        f"ON CONFLICT (spot_id, timestamp_utc) DO UPDATE SET {updates}"
    )

    # One tuple per row, in the same order as the columns
    rows = df.rows()

    conn = sqlite3.connect(db_path)
    try:
        # "with conn" commits if every row works.
        # If any row fails, it undoes the whole batch, so nothing is half saved.
        with conn:
            conn.executemany(sql, rows)
    finally:
        # Always close the connection, even after an error
        conn.close()

    return len(rows)
