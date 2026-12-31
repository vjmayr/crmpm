"""Dates are the local calendar day of the computer the app runs on."""
import calendar
from datetime import date, datetime, timezone


def today():
    return date.today()


def utcnow():
    return datetime.now(timezone.utc)


def add_month(day):
    """The same day next month, or that month's last day (31 Jan -> 28 Feb)."""
    year, month = (day.year + 1, 1) if day.month == 12 else (day.year, day.month + 1)
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))
