"""Formatting shared by the outline and the book: dates, durations, counts.

English names are spelled out here, so the output doesn't depend on the computer's locale.
"""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
DAYS_LONG = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August",
          "September", "October", "November", "December")


def local(ts: int, zone: ZoneInfo) -> datetime:
    return datetime.fromtimestamp(ts, zone)


def dur(seconds: int) -> str:
    """A time span for reading: "<1 min", "45 min", "3 h 05 min", "4 d 10 h"."""
    minutes = seconds // 60
    if minutes < 1:
        return "<1 min"
    if minutes < 60:
        return f"{minutes} min"
    hours, minutes = divmod(minutes, 60)
    if hours < 24:
        return f"{hours} h {minutes:02d} min"
    days, hours = divmod(hours, 24)
    return f"{days} d {hours} h"


def clock(seconds: int) -> str:
    """A media length: "0:42", "12:05", "1:02:03"."""
    h, rest = divmod(seconds, 3600)
    m, s = divmod(rest, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def long_date(d: datetime, year: bool = True) -> str:
    """"Thursday, 1 September 2016"."""
    text = f"{DAYS_LONG[d.weekday()]}, {d.day} {MONTHS[d.month - 1]}"
    return f"{text} {d.year}" if year else text


def short_date(d: datetime, year: bool = False) -> str:
    """"Thu 1 Sep", or "Thu 1 Sep 2016"."""
    text = f"{DAYS[d.weekday()]} {d.day} {MONTHS[d.month - 1][:3]}"
    return f"{text} {d.year}" if year else text


def plural(n: int, word: str, words: str | None = None) -> str:
    return f"{n:,} {word if n == 1 else (words or word + 's')}"
