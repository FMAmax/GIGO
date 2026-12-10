"""Timestamps are always 'YYYY-MM-DDTHH:MM:SS+06:00' (Dhaka). Owner: Member 1."""
import datetime
import re
from functools import lru_cache

TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+06:00$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def is_ts(s) -> bool:
    if not isinstance(s, str) or not TS_RE.match(s):
        return False
    try:
        datetime.datetime.fromisoformat(s)
        return True
    except ValueError:
        return False


def is_date(s) -> bool:
    if not isinstance(s, str) or not DATE_RE.match(s):
        return False
    try:
        datetime.date.fromisoformat(s)
        return True
    except ValueError:
        return False


@lru_cache(maxsize=65536)
def epoch(s: str) -> int:
    return int(datetime.datetime.fromisoformat(s).timestamp())


def dhaka_hour(s: str) -> int:
    return int(s[11:13])


def dhaka_date(s: str) -> datetime.date:
    return datetime.date.fromisoformat(s[:10])


def hour_key(s: str) -> str:
    """Dhaka clock hour bucket, e.g. '2026-12-10T23'."""
    return s[:13]
