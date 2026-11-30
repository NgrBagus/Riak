import logging
import os
from datetime import datetime, timezone
import sys

from pipeline.extract.config import (
    MARINE_URL, MARINE_VARS, CORE_MARINE,
    WEATHER_URL, WEATHER_VARS, CORE_WEATHER,
)
from pipeline.extract.dates import choose_dates
from pipeline.extract.fetch import fetch_hourly
from pipeline.extract.metadata import add_metadata
from pipeline.load.db import create_tables, get_latest_timestamp, get_spot, seed_spot
from pipeline.load.save import insert_data
from pipeline.transform.quality import apply_ranges, check_batch

# Folders are relative to the tidal-wave folder, so run this from there
DATA_DIR = "data"
LOG_DIR = "logs"

SPOT_ID = "uluwatu"

# Everything that differs between the two APIs.
# "grid" names the spots columns that hold the grid point this API should return.
APIS = [
    {
        "name": "marine",
        "url": MARINE_URL,
        "variables": MARINE_VARS,
        "core_columns": CORE_MARINE,
        "table": "marine_hourly",
        "grid": ("marine_grid_lat", "marine_grid_lon"),
    },
    {
        "name": "forecast",
        "url": WEATHER_URL,
        "variables": WEATHER_VARS,
        "core_columns": CORE_WEATHER,
        "table": "weather_hourly",
        "grid": ("weather_grid_lat", "weather_grid_lon"),
    },
]

log = logging.getLogger("ingest")


def setup_logging() -> None:
    """Write log messages to the screen and to logs/ingest.log."""
    os.makedirs(LOG_DIR, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[
            logging.StreamHandler(),
            logging.FileHandler(os.path.join(LOG_DIR, "ingest.log")),
        ],
    )


def ingest_one(api: dict,
               spot: dict) -> int:
    """Fetch, check and save one API. Returns the number of rows saved."""
    name = api["name"]
    table = api["table"]
    now = datetime.now(timezone.utc)

    # 1. Get the latest saved hour (None if the table is empty)
    latest = get_latest_timestamp(table, spot["spot_id"])

    # 2. Choose the dates: 2 years if empty, otherwise latest minus 48 hours
    start_date, end_date, expected_first, expected_last = choose_dates(latest, now)
    log.info("%s: fetching %s to %s", name, start_date, end_date)

    # 3. Fetch
    df, info = fetch_hourly(api["url"], api["variables"], start_date, end_date)

    # 4. Check the whole batch. If anything is wrong, save nothing.
    #    The latest saved hour doesn't move, so the next run fetches the same hours again.
    lat_col, lon_col = api["grid"]
    problems = check_batch(
        df, info,
        expected_lat=spot[lat_col],
        expected_lon=spot[lon_col],
        core_columns=api["core_columns"],
        expected_first=expected_first,
        expected_last=expected_last,
    )
    if problems:
        for problem in problems:
            log.error("%s: %s", name, problem)
        log.error("%s: nothing saved, the next run will retry", name)
        return 0

    # 5. Replace impossible values with null and flag them
    df = apply_ranges(df)
    flagged = df["quality_flag"].is_not_null().sum()
    if flagged:
        log.warning("%s: %d rows have values outside their range", name, flagged)

    # 6. Add spot_id, grid point, source and fetch time
    df = add_metadata(df, info, spot["spot_id"], name)

    # 7. Save: new hours are inserted, saved hours are updated
    saved = insert_data(df, table)
    log.info("%s: saved %d rows", name, saved)
    return saved


def main() -> None:
    setup_logging()

    # Make sure the database folder, tables and spot row exist
    os.makedirs(DATA_DIR, exist_ok=True)
    create_tables()
    seed_spot()
    spot = get_spot(SPOT_ID)

    # Run each API on its own, so a crash in one doesn't stop the other
    failures = 0
    for api in APIS:
        try:
            saved = ingest_one(api, spot)
            if saved == 0:
                failures += 1
        except Exception:
            log.exception("%s: failed, nothing saved", api["name"])
            failures += 1

    if failures:
        sys.exit(1)

if __name__ == "__main__":
    main()
