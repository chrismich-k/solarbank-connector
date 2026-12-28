import asyncio
from datetime import UTC, date, datetime, timedelta

import pytest

from solarbank_connector.anker import to_day
from solarbank_connector.energy import LOCAL, METERS
from solarbank_connector.sync import NoStart, sync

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
        self.rejects = 0

    def last(self, until=None):
        return {
            meter: max(before)
            for meter, states in self.stored.items()
            if (
                before := [
                    (at, e)
                    for at, e in states.items()
                    if until is None or at <= until
                ]
            )
        }

    def send(self, readings):
        if self.fails:
            raise OSError
        for meter, states in readings.items():
            for at, energy in states:
                assert at not in self.stored[meter], "sent twice"
                self.stored[meter][at] = energy
            values = [e for _, e in sorted(self.stored[meter].items())]
            assert values == sorted(values)
        return self.rejects


@pytest.fixture
def app():
    return App()


def run(app, now, start=START):
    now = now.astimezone(LOCAL)

    async def fetch(day):
        over = day < now.date()
        return cloud(day, 1440 if over else now.hour * 60 + now.minute)

    return asyncio.run(sync(app, now, fetch, start))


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
def test_totals_do_not_depend_on_the_runs(app, hours):
    now = datetime(2026, 3, 27, 0, 23, tzinfo=LOCAL).astimezone(UTC)
    end = datetime(2026, 4, 3, 3, 0, tzinfo=LOCAL)
    while now < end:
        run(app, now)
        now += timedelta(hours=hours)
    run(app, end)
    midnight = datetime(2026, 4, 3, tzinfo=LOCAL).astimezone(UTC)
    for meter, energy in expected(7).items():
        # the app rounds to 1 Wh, once a day
        assert app.stored[meter][midnight] == pytest.approx(energy, abs=0.004)


def test_catches_up_after_a_failure(app):
    now = datetime(2026, 3, 27, 12, 23, tzinfo=LOCAL)
    app.fails = True
    with pytest.raises(OSError):
        run(app, now)
    app.fails = False
    run(app, now)
    once = dict(app.stored["production"])
    run(app, now)
    assert app.stored["production"] == once
    assert max(once) == datetime(2026, 3, 27, 12, 0, tzinfo=LOCAL)


def test_waits_for_the_end_of_yesterday(app):
    run(app, datetime(2026, 3, 28, 1, 23, tzinfo=LOCAL))
    start = datetime(2026, 3, 27, tzinfo=LOCAL)
    assert app.stored["production"] == {start: 0.0}
    run(app, datetime(2026, 3, 28, 2, 23, tzinfo=LOCAL))
    assert datetime(2026, 3, 27, 23, tzinfo=UTC) in app.stored["production"]


def test_needs_a_start_only_without_readings(app):
    now = datetime(2026, 3, 28, 12, 0, tzinfo=LOCAL)
    for start in (None, date(2026, 3, 29)):
        with pytest.raises(NoStart):
            run(app, now, start)
    run(app, now)
    run(app, now + timedelta(hours=1), None)
    assert max(app.stored["production"]) == datetime(
        2026, 3, 28, 12, 40, tzinfo=LOCAL
    )


def test_continues_each_meter_from_its_own_reading(app):
    at = datetime(2026, 3, 28, tzinfo=LOCAL)
    app.stored["production"][at - timedelta(days=1)] = 100.0
    app.stored["battery_charge"][at] = 50.0
    app.stored["battery_discharge"][at] = 40.0
    run(app, datetime(2026, 3, 29, 3, 0, tzinfo=LOCAL), None)
    midnight = datetime(2026, 3, 29, tzinfo=LOCAL)
    d = cloud(date(2026, 3, 28))
    assert app.stored["production"][midnight] == pytest.approx(106, abs=0.002)
    assert app.stored["battery_charge"][midnight] == pytest.approx(
        50 + d.charge_total, abs=0.002
    )


def test_first_reading_during_a_day(app):
    """Entered by hand: only the energy after it counts."""
    noon = datetime(2026, 3, 27, 12, 30, tzinfo=LOCAL)
    for meter in METERS:
        app.stored[meter][noon] = 1000.0
    run(app, datetime(2026, 3, 28, 3, 0, tzinfo=LOCAL), None)
    midnight = datetime(2026, 3, 28, tzinfo=LOCAL)
    added = app.stored["production"][midnight] - 1000
    assert 1 < added < 2


def test_day_without_curves(app):
    async def fetch(day):
        return to_day({"solar_total": "1.5"}, {})

    now = datetime(2026, 3, 28, 12, 0, tzinfo=LOCAL)
    asyncio.run(sync(app, now, fetch, START))
    assert list(app.stored["production"].values()) == [0.0, 1.5]


def test_reports_rejected_readings(app):
    app.rejects = 2
    assert run(app, datetime(2026, 3, 27, 12, 0, tzinfo=LOCAL)) == 4
