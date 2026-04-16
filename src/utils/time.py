import time
from dataclasses import dataclass
from datetime import time as dtime
from datetime import datetime, timedelta
from datetime import timezone

from src.utils.common import get_rnd


@dataclass
class NextWeek:
    monday: datetime
    sunday: datetime
    ident: str


def get_next_week(week_offset: int = 1, ident: str = None) -> NextWeek:
    if ident:
        year, month, week = map(int, ident.split("_"))
        week += week_offset

        first_day = datetime(year, month, 1)
        first_weekday = first_day.weekday()

        if first_weekday == 0:
            first_monday = first_day
        else:
            first_monday = first_day + timedelta(days=(7 - first_weekday))

        monday = first_monday + timedelta(weeks=week - 1)
        sunday = monday + timedelta(days=6)

        return NextWeek(monday=monday, sunday=sunday, ident=ident)

    today = datetime.today()
    days_until_next_monday = -today.weekday() + 7
    next_monday = datetime.combine(today + timedelta(days=days_until_next_monday + 7 * (week_offset - 1)),
                                   datetime.min.time())
    next_sunday = datetime.combine(next_monday + timedelta(days=6), datetime.max.time())

    first_day_of_month = next_monday.replace(day=1)
    first_day_weekday = first_day_of_month.weekday()
    adjusted_dom = next_monday.day + first_day_weekday
    week_number_of_month = (adjusted_dom - 1) // 7 + 1
    month_number = next_monday.month
    year_number = next_monday.year
    next_week_ident = f"{year_number}_{month_number:02}_{week_number_of_month:02}"

    return NextWeek(monday=next_monday, sunday=next_sunday, ident=next_week_ident)


def format_seconds(seconds: int | float, decimals: int = 0) -> str:
    d = int(seconds) // 86400
    h = (int(seconds) % 86400) // 3600
    m = (int(seconds) % 3600) // 60
    s = seconds % 60

    parts = []
    if d:
        parts.append(f"{d}d")
    if h:
        parts.append(f"{h}h")
    if m:
        parts.append(f"{m}m")
    if s or not parts:
        parts.append(f"{s:.{decimals}f}s")
    return "".join(parts)


def time_str_to_t(time_str: str) -> dtime:
    try:
        hour_str, minute_str = time_str.split(":")
        if len(hour_str) != 2 or len(minute_str) != 2:
            raise ValueError(f"Time scalars should have two digits always")
        hour, minute = int(hour_str), int(minute_str)
    except Exception:
        raise ValueError(f"Invalid format: {time_str}")

    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError(f"Invalid time range: {time_str}")

    return dtime(hour, minute)


def weekday_time_str_to_dt(weekday_time_str: str, week_offset: int = 0, next_date: bool = False) -> datetime:
    day_str, time_str = weekday_time_str.strip().lower().split(maxsplit=1)
    t = time_str_to_t(time_str)

    weekdays = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}
    if day_str not in weekdays:
        raise ValueError(f"Invalid weekday: {day_str}")

    now = now_utc()
    days_ahead = (weekdays[day_str] - now.weekday()) % 7
    target = now + timedelta(days=days_ahead + week_offset * 7)
    target = target.replace(hour=t.hour, minute=t.minute, second=0, microsecond=0)

    if next_date and target <= now:
        target += timedelta(days=7)

    return target


def now_utc(tz_aware: bool = True) -> datetime:
    if tz_aware:
        return datetime.now(timezone.utc)
    return datetime.now()


def sleep_rnd(min_seconds: int | float, max_seconds: int | float):
    duration = get_rnd(min_seconds, max_seconds)
    print(f"Sleeping for {format_seconds(duration)}...")
    time.sleep(duration)


def dt_rnd(dt: datetime, max_seconds_offset: int) -> datetime:
    rnd_offset = timedelta(seconds=get_rnd(0, max_seconds_offset))
    return dt + rnd_offset
