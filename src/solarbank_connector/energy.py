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
class Counters:
    """`total`: exact energy, `last`: last reading, both by meter."""

    total: dict[str, float]
    last: dict[str, float]

    def copy(self) -> Counters:
        return Counters(dict(self.total), dict(self.last))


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


def day_readings(
    day: date, data: Day, counters: Counters, sent: Readings, now: int = DAY
) -> Readings:
    """All readings of a day. Raises `counters` by the day.

    `now`: minute until which the totals count, if the day is not over.
    `sent`: readings sent before; they stay as they are, as the app never
    changes a stored reading, and the rest of the day continues from them.
    """
    ends, energy = _day_energy(data, now)
    times = [_utc(day, end) for end in ends]
    total, last = counters.total, counters.last
    readings: Readings = {}
    for meter, parts in energy.items():
        state = total[meter]
        # one by one: another order would round some readings differently
        for part in parts:
            total[meter] += part
        done = list(sent.get(meter, []))
        out = list(done)
        since = done[-1][0] if done else None
        if done:
            state = done[-1][1]
            is_open = [
                end <= now and (at is None or at > done[-1][0])
                for at, end in zip(times, ends, strict=True)
            ]
            # the rest in the shape of the rest of the curve
            rest = max(0.0, total[meter] - state)
            if any(is_open):
                shape = [
                    p if o else 0.0
                    for p, o in zip(parts, is_open, strict=True)
                ]
                parts = _spread(rest, shape, [float(o) for o in is_open])
            else:
                parts = [0.0] * len(parts)
        for end, at, part in zip(ends, times, parts, strict=True):
            if end > now:
                break
            state += part
            if at and (since is None or at > since):
                # a counter never runs back, also if an earlier state was
                # a little too high
                last[meter] = max(round(state, 3), last[meter])
                out.append((at, last[meter]))
        if done:
            last[meter] = max(last[meter], done[-1][1])
        readings[meter] = out
    return readings
