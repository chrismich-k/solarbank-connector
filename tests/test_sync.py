import asyncio
import json
from datetime import UTC, date, datetime, timedelta

import pytest

from solarbank_connector.anker import to_day
from solarbank_connector.energy import LOCAL, METERS, Counters
from solarbank_connector.sync import State, sync

START = date(2026, 3, 27)  # summer time starts on the 29th


def cloud(day, until=1440):
    """Invented answers of the Anker cloud, up to a minute of the day."""
    minutes = range(0, 1441, 20)

    def points(first, last, watts):
        return [
            {
                "time": f"{m // 60 % 24:02}:{m % 60:02}",
                "value": str(watts if first < m < last and m <= until else 0),
            }
            for m in minutes
        ]

    part = max(0, min(until, 1000) - 500) / 500
    evening = max(0, min(until, 1400) - 1100) / 300
    charge = part * (1 + day.day / 100)
    return to_day(
        {"power": points(500, 1000, 400), "solar_total": f"{3 * part:.4f}"},
        {
            "power": points(1100, 1400, 150),
            "charge_trend": points(500, 1000, -120),
            "charge_total": f"{charge:.2f}",
            "discharge_total": f"{3 * part - charge + 0.9 * evening:.2f}",
        },
    )


class App:
    """Like the API: never changes a reading, rejects what does not fit."""

    def __init__(self):
        self.stored = {meter: {} for meter in METERS}
        self.fails = False

    def send(self, readings):
        if self.fails:
            raise OSError
        for meter, states in readings.items():
            for at, energy in states:
                assert self.stored[meter].setdefault(at, energy) == energy
            values = [e for _, e in sorted(self.stored[meter].items())]
            assert values == sorted(values)
        return 0


@pytest.fixture
def file(tmp_path):
    zero = dict.fromkeys(METERS, 0.0)
    State(START, Counters(dict(zero), dict(zero))).save(tmp_path / "seed")
    return tmp_path / "state.json"


def run(file, app, now):
    now = now.astimezone(LOCAL)

    async def fetch(day):
        over = day < now.date()
        return cloud(day, 1440 if over else now.hour * 60 + now.minute)

    state = State.load(file, file.parent / "seed")
    return asyncio.run(
        sync(state, now, fetch, app.send, lambda s: s.save(file))
    )


def expected(days):
    total = dict.fromkeys(METERS, 0.0)
    for i in range(days):
        d = cloud(START + timedelta(days=i))
        total["production"] += d.solar_total
        total["battery_charge"] += d.charge_total
        total["battery_discharge"] += (
            d.output_total - d.solar_total + d.charge_total
        )
    return total


@pytest.mark.parametrize("hours", [1, 5, 31, 200])
def test_totals_do_not_depend_on_the_runs(file, hours):
    app = App()
    now = datetime(2026, 3, 27, 0, 23, tzinfo=LOCAL).astimezone(UTC)
    end = datetime(2026, 4, 3, 3, 0, tzinfo=LOCAL)
    while now < end:
        run(file, app, now)
        now += timedelta(hours=hours)
    run(file, app, end)
    midnight = datetime(2026, 4, 3, tzinfo=LOCAL).astimezone(UTC)
    for meter, energy in expected(7).items():
        assert app.stored[meter][midnight] == pytest.approx(energy, abs=0.002)


def test_repeats_what_was_not_sent(file):
    app = App()
    now = datetime(2026, 3, 27, 12, 23, tzinfo=LOCAL)
    app.fails = True
    with pytest.raises(OSError):
        run(file, app, now)
    unsent = json.loads(file.read_text())["unsent"]
    assert unsent["production"]
    app.fails = False
    run(file, app, now + timedelta(hours=1))
    for at, energy in unsent["production"]:
        assert app.stored["production"][datetime.fromisoformat(at)] == energy
    assert not json.loads(file.read_text())["unsent"]


def test_waits_for_the_end_of_yesterday(file):
    app = App()
    run(file, app, datetime(2026, 3, 28, 1, 23, tzinfo=LOCAL))
    assert not app.stored["production"]
    run(file, app, datetime(2026, 3, 28, 2, 23, tzinfo=LOCAL))
    assert datetime(2026, 3, 27, 23, tzinfo=UTC) in app.stored["production"]


def test_leaves_out_the_newest_values(file):
    app = App()
    run(file, app, datetime(2026, 3, 27, 12, 23, tzinfo=LOCAL))
    newest = max(app.stored["production"])
    assert newest == datetime(2026, 3, 27, 12, 0, tzinfo=LOCAL)


def test_day_without_curves(file):
    app = App()

    async def fetch(day):
        return to_day({"solar_total": "1.5"}, {})

    state = State.load(file, file.parent / "seed")
    now = datetime(2026, 3, 28, 12, 0, tzinfo=LOCAL)
    asyncio.run(sync(state, now, fetch, app.send, lambda s: None))
    assert list(app.stored["production"].values()) == [1.5]


def test_reports_rejected_readings(file):
    state = State.load(file, file.parent / "seed")

    async def fetch(day):
        return cloud(day, 720)

    now = datetime(2026, 3, 27, 12, 0, tzinfo=LOCAL)
    assert asyncio.run(
        sync(state, now, fetch, lambda r: 2, lambda s: s.save(file))
    )
    assert not state.unsent
