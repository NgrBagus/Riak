import sqlite3
from contextlib import closing
from datetime import datetime, timezone

# Path to the SQLite database, relative to the tidal-wave folder
DB_PATH = "data/tidal_wave.db"

CREATE_SPOTS = """
CREATE TABLE IF NOT EXISTS spots (
    spot_id          TEXT PRIMARY KEY,
    name             TEXT NOT NULL,
    request_lat      REAL NOT NULL,
    request_lon      REAL NOT NULL,
    marine_grid_lat  REAL NOT NULL,
    marine_grid_lon  REAL NOT NULL,
    weather_grid_lat REAL NOT NULL,
    weather_grid_lon REAL NOT NULL
);
"""

# TODO: CREATE_MARINE for marine_hourly
CREATE_MARINE = """
CREATE TABLE IF NOT EXISTS marine_hourly (
    spot_id                     TEXT NOT NULL,
    timestamp_utc               TEXT NOT NULL,
    wave_height                 REAL,
    swell_wave_height           REAL,
    swell_wave_direction        REAL,
    swell_wave_period           REAL,
    sea_level_height_msl        REAL,
    wave_period                 REAL,
    wind_wave_height            REAL,
    wind_wave_period            REAL,
    wind_wave_direction         REAL,
    wave_height_previous_day1   REAL,
    grid_lat                    REAL NOT NULL,
    grid_lon                    REAL NOT NULL,
    source_api                  TEXT NOT NULL,
    fetched_at                  TEXT NOT NULL,
    quality_flag                TEXT,
    PRIMARY KEY (spot_id, timestamp_utc)
);
"""

# TODO: CREATE_WEATHER for weather_hourly
CREATE_WEATHER = """
CREATE TABLE IF NOT EXISTS weather_hourly (
    spot_id                             TEXT NOT NULL,
    timestamp_utc                       TEXT NOT NULL,
    wind_speed_10m                      REAL,
    wind_direction_10m                  REAL,
    wind_gusts_10m                      REAL,
    wind_speed_10m_previous_day1        REAL,
    wind_direction_10m_previous_day1    REAL,
    grid_lat                            REAL NOT NULL,
    grid_lon                            REAL NOT NULL,
    source_api                          TEXT NOT NULL,
    fetched_at                          TEXT NOT NULL,
    quality_flag                        TEXT,
    PRIMARY KEY (spot_id, timestamp_utc)
);
"""

# Saves the Uluwatu row once. "OR IGNORE" makes running it again do nothing.
SEED_SPOT = """
INSERT OR IGNORE INTO spots VALUES
('uluwatu', 'Uluwatu', -8.85, 115.05, -8.875, 115.04167, -8.822495, 115.08196);
"""

# Only these tables can be read by name, because the name goes into the SQL text
ALLOWED_TABLES = {"marine_hourly", "weather_hourly"}


def create_tables(db_path: str = DB_PATH) -> None:
    """Create the three tables if they don't exist yet."""
    # closing() closes the connection at the end, even after an error
    with closing(sqlite3.connect(db_path)) as conn:
        # "with conn" commits if everything works
        with conn:
            conn.execute(CREATE_SPOTS)
            conn.execute(CREATE_MARINE)
            conn.execute(CREATE_WEATHER)


def seed_spot(db_path: str = DB_PATH) -> None:
    """Save the Uluwatu row in spots, if it isn't there yet."""
    with closing(sqlite3.connect(db_path)) as conn:
        with conn:
            conn.execute(SEED_SPOT)


def get_spot(spot_id: str,
             db_path: str = DB_PATH) -> dict:
    """Read one spot, including the grid points each API should return."""
    with closing(sqlite3.connect(db_path)) as conn:
        # Row lets us read columns by name, like row["marine_grid_lat"]
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT * FROM spots WHERE spot_id = ?", (spot_id,)).fetchone()

    if row is None:
        raise ValueError(f"unknown spot: {spot_id}")

    return dict(row)


def get_latest_timestamp(table: str,
                         spot_id: str,
                         db_path: str = DB_PATH) -> datetime | None:

    if table not in ALLOWED_TABLES:
        raise ValueError(f"Unknown table: {table}")

    with closing(sqlite3.connect(db_path)) as conn:
        sql = f"SELECT MAX(timestamp_utc) FROM {table} WHERE spot_id = ?"
        latest = conn.execute(sql, (spot_id,)).fetchone()[0]

    # The result is None if the table is empty or has no rows for this spot
    if latest is None:
        return None

    return datetime.strptime(latest, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)

if __name__ == "__main__":
    create_tables()
    seed_spot()