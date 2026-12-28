"""Continues the meters where the app has their last readings."""

import logging
from collections.abc import Awaitable, Callable
from datetime import date, datetime, timedelta
from typing import Protocol

from solarbank_connector.app import LastReadings
from solarbank_connector.energy import (
    LOCAL,
    METERS,
    Counter,
    Day,
    Readings,
    local_midnight,
    new_readings,
)

log = logging.getLogger(__name__)

STEP = 20  # minutes between the points of Anker's curves
# Yesterday counts as complete only from this hour on: the Solarbank may
# deliver its last values late
COMPLETE_FROM_HOUR = 2


class NoStart(Exception):
    pass


class AppLike(Protocol):
    def last(self, until: datetime | None = None) -> LastReadings: ...
    def send(self, readings: Readings) -> int: ...


def _counters(app: AppLike) -> dict[str, Counter]:
    counters = {}
    for meter, (at, energy) in app.last().items():
        if meter not in METERS:
            continue
        day = at.astimezone(LOCAL).date()
        midnight = local_midnight(day)
        before = app.last(until=midnight).get(meter)
        # an older one says nothing about the energy of this day
        start = before[1] if before and before[0] == midnight else None
        counters[meter] = Counter(at, energy, day, start)
    return counters


async def sync(
    app: AppLike,
    now: datetime,
    fetch: Callable[[date], Awaitable[Day]],
    start: date | None = None,
) -> int:
    """`start`: first day of meters without readings.
    Returns how many readings the app rejected."""
    now = now.astimezone(LOCAL)
    today = now.date()
    rejected = 0

    def send(readings: Readings) -> None:
        nonlocal rejected
        if any(readings.values()):
            rejected += app.send(readings)

    counters = _counters(app)
    missing = [meter for meter in METERS if meter not in counters]
    if missing:
        if start is None or start > today:
            raise NoStart(
                f"no readings of {', '.join(missing)} yet: set START_DATE to "
                "the first day to load (not in the future)"
            )
        midnight = local_midnight(start)
        send({meter: [(midnight, 0.0)] for meter in missing})
        for meter in missing:
            counters[meter] = Counter(midnight, 0.0, start, 0.0)

    day = min(counter.day for counter in counters.values())
    while day < today:
        if day == today - timedelta(days=1) and now.hour < COMPLETE_FROM_HOUR:
            log.info("%s may not be complete yet", day)
            return rejected
        send(new_readings(day, await fetch(day), counters))
        log.info("%s is complete", day)
        day += timedelta(days=1)

    # the newest step is left out: Anker may still change it
    minute = (now.hour * 60 + now.minute) // STEP * STEP
    if minute < 2 * STEP:
        return rejected
    data = await fetch(today)
    if not data.solar_w:
        log.info("no values of today yet")
        return rejected
    until = now.replace(
        hour=minute // 60, minute=minute % 60, second=0, microsecond=0
    ) - timedelta(minutes=STEP)
    readings = new_readings(today, data, counters, minute)
    send(
        {
            meter: [(at, energy) for at, energy in states if at <= until]
            for meter, states in readings.items()
        }
    )
    return rejected
