from datetime import datetime, timedelta

def choose_dates(latest: datetime | None,
                 now: datetime) -> tuple[str, str, datetime, datetime]:

    if latest is None:
        start = now - timedelta(days=730)
    else:
        start = latest - timedelta(hours=48)

    start_date = start.strftime("%Y-%m-%d")
    end_date = now.strftime("%Y-%m-%d")

    expected_first = start.replace(hour=0, minute=0, second=0, microsecond=0)
    expected_last = now.replace(minute=0, second=0, microsecond=0)

    return start_date, end_date, expected_first, expected_last