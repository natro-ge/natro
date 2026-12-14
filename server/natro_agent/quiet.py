"""Quiet hours: at night, what isn't urgent waits for the morning.

NATRO_QUIET_HOURS is "23:00-08:00" by default (a span past midnight is fine; "off" turns them off). In them a
watcher's alert that isn't urgent (an email, a notification he asked to see) is held and shown when they end
(watchers.py). Not held: urgent alerts (meetings, what he said to say out loud), reminders (he set their time), and
what he asked for himself.
"""
import os
import re
from datetime import datetime, time, timedelta

DEFAULT = "23:00-08:00"


def hours(setting=None):
    """(start, end) as times, or None when off or unreadable."""
    setting = (setting if setting is not None else os.environ.get("NATRO_QUIET_HOURS", DEFAULT)).strip().lower()
    found = re.fullmatch(r"(\d{1,2}):(\d\d)\s*-\s*(\d{1,2}):(\d\d)", setting)
    if setting in ("", "off", "none", "no") or not found:
        return None
    h1, m1, h2, m2 = map(int, found.groups())
    if h1 > 23 or h2 > 23 or m1 > 59 or m2 > 59 or (h1, m1) == (h2, m2):
        return None
    return time(h1, m1), time(h2, m2)


def until(now, span=None):
    """When the quiet hours now is in end (a datetime in now's zone), or None when now isn't in them."""
    span = span if span is not None else hours()
    if not span:
        return None
    start, end = span
    clock = now.time().replace(tzinfo=None)
    inside = start <= clock < end if start < end else clock >= start or clock < end
    if not inside:
        return None
    day = now.date() if clock < end else now.date() + timedelta(days=1)
    return datetime.combine(day, end, tzinfo=now.tzinfo)
