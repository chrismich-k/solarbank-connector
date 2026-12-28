"""Turns a day's data of the Anker cloud into readings of energy meters.

Anker's curves have gaps and overstate the battery, its daily totals are
consistent. So the curves only spread the day's totals:
    production        = solar_total
    battery_charge    = charge_total
    battery_discharge = output_total - solar_total + charge_total
(output: everything the Solarbank gave off).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

# Anker's days and times
LOCAL = ZoneInfo("Europe/Berlin")
METERS = ("production", "battery_charge", "battery_discharge")
DAY = 1440  # minutes

type Curve = Sequence[tuple[int, float]]  # minute of the day, W
type Readings = dict[str, list[tuple[datetime, float]]]  # kWh by meter


@dataclass
class Day:
    solar_w: Curve
    charge_w: Curve
    discharge_w: Curve
    solar_total: float
    charge_total: float
    output_total: float


@dataclass
class Counter:
    """How far a meter has got."""

    at: datetime  # of the last reading
    energy: float
    day: date  # first day that is not finished
    # energy at the start of the day; None: no reading then
    day_start: float | None


def _steps(curve: Curve) -> list[float]:
    """Energy between the points of a curve."""
    return [
        (m2 - m1) / 60 * (w1 + w2) / 2
        for (m1, w1), (m2, w2) in zip(curve, curve[1:], strict=False)
    ]


def _spread(total: float, *shapes: list[float]) -> list[float]:
    """The total in the first shape with any energy."""
    shape = next((s for s in shapes if sum(s) > 0), [1.0] * len(shapes[0]))
    return [total * s / sum(shape) for s in shape]


def _utc(day: date, minute: int) -> datetime | None:
    """None for times that do not exist when summer time starts."""
    naive = datetime.combine(day, time()) + timedelta(minutes=minute)
    at = naive.replace(tzinfo=LOCAL).astimezone(UTC)
    exists = at.astimezone(LOCAL).replace(tzinfo=None) == naive
    return at if exists else None


def _day_energy(
    data: Day, now: int
) -> tuple[list[int], dict[str, list[float]]]:
    """Ends of the steps, and the energy in each of them by meter."""
    curves = [data.solar_w, data.charge_w, data.discharge_w]
    if not any(curves):
        # nothing but totals: evenly over the day
        curves = [[(0, 0.0), (DAY, 0.0)]] * 3
    ends = [minute for minute, _ in curves[0]][1:]
    if not ends or any([m for m, _ in c][1:] != ends for c in curves):
        raise ValueError("curves do not match")
    # no energy after the newest value
    solar, charge, discharge = (
        [e if end <= now else 0.0 for e, end in zip(s, ends, strict=True)]
        for s in map(_steps, curves)
    )
    # never below zero: rounded totals, or energy still in the electronics
    discharged = max(
        0.0, data.output_total - data.solar_total + data.charge_total
    )
    return ends, {
        "production": _spread(data.solar_total, solar, discharge),
        "battery_charge": _spread(data.charge_total, charge, solar),
        "battery_discharge": _spread(discharged, discharge, solar),
    }


def local_midnight(day: date) -> datetime:
    return datetime.combine(day, time(), LOCAL).astimezone(UTC)


def _continue(
    counter: Counter,
    times: list[datetime | None],
    ends: list[int],
    parts: list[float],
    now: int,
) -> list[tuple[datetime, float]]:
    """New readings of a meter. Raises the counter to the last of them."""
    is_open = [
        end <= now and (at is None or at > counter.at)
        for at, end in zip(times, ends, strict=True)
    ]
    if not any(is_open):
        return []
    shape = [p if o else 0.0 for p, o in zip(parts, is_open, strict=True)]
    if counter.day_start is None:
        rest = sum(shape)
    else:
        # a counter never runs back, also if an earlier reading of the day
        # was a little too high
        rest = max(0.0, counter.day_start + sum(parts) - counter.energy)
    new = []
    for at, is_new, part in zip(
        times,
        is_open,
        _spread(rest, shape, [float(o) for o in is_open]),
        strict=True,
    ):
        counter.energy += part
        if at and is_new:
            counter.at = at
            new.append((at, round(counter.energy, 3)))
    return new


def new_readings(
    day: date, data: Day, counters: dict[str, Counter], now: int = DAY
) -> Readings:
    """Readings of a day after the last ones. Raises the counters.

    The app never changes a stored reading, so the rest of the day's energy
    is spread over the rest of its curve.
    `now`: minute until which the totals count, if the day is not over.
    """
    ends, energy = _day_energy(data, now)
    times = [_utc(day, end) for end in ends]
    readings: Readings = {}
    for meter, counter in counters.items():
        if counter.day > day:
            continue
        readings[meter] = _continue(counter, times, ends, energy[meter], now)
        if now == DAY:
            counter.day = day + timedelta(days=1)
            counter.day_start = counter.energy
    return readings
