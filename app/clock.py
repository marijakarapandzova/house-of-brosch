"""Демо часовник: прототипот „живее“ на 1 март 2027, недела пред 8 март, како во мокапите.

Со DEMO_TODAY=off се користи вистинскиот датум.
"""
import os
from datetime import date, datetime, time

_DEFAULT = "2027-03-01"


def today() -> date:
    value = os.getenv("DEMO_TODAY", _DEFAULT)
    if value.lower() == "off":
        return date.today()
    return date.fromisoformat(value)


def now() -> datetime:
    real = datetime.now()
    return datetime.combine(today(), time(real.hour, real.minute, real.second))
