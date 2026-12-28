"""Continues the meters day by day, from a state that survives the runs."""

import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Self

from solarbank_connector.energy import (
    LOCAL,
    METERS,
    Counters,
    Day,
    Readings,
    day_readings,
)

log = logging.getLogger(__name__)

STEP = 20  # minutes between the points of Anker's curves
# Yesterday counts as complete only from this hour on: the Solarbank may
# deliver its last values late
COMPLETE_FROM_HOUR = 2


def _dump(readings: Readings) -> dict[str, list[list[Any]]]:
    return {
        meter: [[at.isoformat(), energy] for at, energy in states]
        for meter, states in readings.items()
    }


def _load(data: dict[str, list[list[Any]]]) -> Readings:
    return {
        meter: [(datetime.fromisoformat(at), e) for at, e in states]
        for meter, states in data.items()
    }


@dataclass
class State:
    day: date  # first day that is not finished
    counters: Counters  # at the start of the day
    sent: Readings = field(default_factory=dict)  # of the day so far
    # Saved before they are sent: Anker may correct its values, so they
    # could not be calculated again after a failure
    unsent: Readings = field(default_factory=dict)

    @classmethod
    def load(cls, file: Path, seed: Path) -> Self:
        if not file.exists():
            log.info("no state yet, starting from the seed")
            file = seed
        data = json.loads(file.read_text())
        if any(set(data[k]) != set(METERS) for k in ("total", "last")):
            raise ValueError("state without all meters")
        return cls(
            date.fromisoformat(data["day"]),
            Counters(data["total"], data["last"]),
            _load(data["sent"]),
            _load(data.get("unsent", {})),
        )

    def save(self, file: Path) -> None:
        new = file.with_suffix(".tmp")
        new.write_text(
            json.dumps(
                {
                    "day": self.day.isoformat(),
                    "total": self.counters.total,
                    "last": self.counters.last,
                    "sent": _dump(self.sent),
                    "unsent": _dump(self.unsent),
                }
            )
        )
        new.replace(file)


def _new(readings: Readings, sent: Readings) -> Readings:
    return {m: r[len(sent.get(m, [])) :] for m, r in readings.items()}


async def sync(
    state: State,
    now: datetime,
    fetch: Callable[[date], Awaitable[Day]],
    send: Callable[[Readings], int],
    save: Callable[[State], None],
) -> int:
    """Returns how many readings the app rejected."""
    now = now.astimezone(LOCAL)
    today = now.date()
    rejected = 0

    def deliver() -> None:
        nonlocal rejected
        if any(state.unsent.values()):
            save(state)
            rejected += send(state.unsent)
        # rejected ones, too: they would be rejected again
        state.unsent = {}
        save(state)

    deliver()
    while state.day < today:
        yesterday = today - timedelta(days=1)
        if state.day == yesterday and now.hour < COMPLETE_FROM_HOUR:
            log.info("%s may not be complete yet", state.day)
            return rejected
        data = await fetch(state.day)
        readings = day_readings(state.day, data, state.counters, state.sent)
        state.unsent = _new(readings, state.sent)
        log.info("%s is complete", state.day)
        state.sent = {}
        state.day += timedelta(days=1)
        deliver()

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
    # a copy: the day is not over
    readings = day_readings(
        today, data, state.counters.copy(), state.sent, minute
    )
    readings = {
        meter: [(at, energy) for at, energy in states if at <= until]
        for meter, states in readings.items()
    }
    state.unsent = _new(readings, state.sent)
    state.sent = readings
    deliver()
    return rejected
