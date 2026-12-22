"""Calendar helpers for monthly acquisition requests."""

import re
from datetime import date, timedelta


def month_start(text):
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}", text):
        raise ValueError(f"Expected YYYY-MM, got {text!r}")
    return date.fromisoformat(text + "-01")


def next_month(month):
    return (month.replace(day=28) + timedelta(days=4)).replace(day=1)
