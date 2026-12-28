"""Reads the days of a Solarbank from the Anker cloud (unofficial API)."""

import asyncio
import logging
import re
from datetime import date, datetime, time
from typing import Any

from aiohttp import ClientSession
from anker_solix_api.api import AnkerSolixApi

from solarbank_connector.energy import Day

log = logging.getLogger(__name__)

# seconds between queries: the cloud allows about 10 per minute
PAUSE = 7
RETRY_PAUSES = (60, 180)


class AnkerError(Exception):
    """Without serial numbers, IDs or credentials: it ends up in the log."""


def _curve(points: list[dict[str, Any]] | None) -> list[tuple[int, float]]:
    curve = []
    for i, point in enumerate(points or []):
        hour, minute = point["time"].split(":")
        at = int(hour) * 60 + int(minute)
        # the last point is midnight, too
        if i and at == 0:
            at = 1440
        curve.append((at, abs(float(point["value"] or 0))))
    return curve


def to_day(solar: dict[str, Any], battery: dict[str, Any]) -> Day:
    return Day(
        solar_w=_curve(solar.get("power")),
        charge_w=_curve(battery.get("charge_trend")),
        discharge_w=_curve(battery.get("power")),
        solar_total=float(solar.get("solar_total") or 0),
        charge_total=float(battery.get("charge_total") or 0),
        # everything the Solarbank gave off, despite its name
        output_total=float(battery.get("discharge_total") or 0),
    )


class Anker:
    def __init__(
        self, session: ClientSession, user: str, password: str, country: str
    ):
        # the library logs mail addresses and serial numbers
        silent = logging.getLogger("anker_solix_api.silent")
        silent.addHandler(logging.NullHandler())
        silent.propagate = False
        self._secrets = (user, password)
        self._api = AnkerSolixApi(user, password, country, session, silent)
        self._site = self._device = ""

    def _describe(self, error: Exception) -> str:
        text = f"{type(error).__name__}: {error}"
        for secret in self._secrets:
            text = text.replace(secret, "***")
        return re.sub(r"\b[A-Z0-9]{14,}\b|[0-9a-f-]{30,}", "<id>", text)[:300]

    async def connect(self) -> None:
        try:
            await self._api.async_authenticate()
            await self._api.update_sites()
        except Exception as e:
            raise AnkerError(self._describe(e)) from None
        if len(self._api.sites) != 1 or len(self._api.devices) != 1:
            raise AnkerError(
                f"expected one system with one device, found "
                f"{len(self._api.sites)} and {len(self._api.devices)}"
            )
        self._site = next(iter(self._api.sites))
        self._device = next(iter(self._api.devices))

    async def _query(self, day: date, kind: str) -> dict[str, Any]:
        start = datetime.combine(day, time())
        problem = ""
        for pause in (PAUSE, *RETRY_PAUSES):
            await asyncio.sleep(pause)
            try:
                answer = await self._api.energy_analysis(
                    siteId=self._site,
                    deviceSn=self._device,
                    rangeType="day",
                    startDay=start,
                    endDay=start,
                    devType=kind,
                )
            except Exception as e:
                problem = self._describe(e)
            else:
                if answer:
                    return answer
                problem = "empty answer"
            log.warning("%s of %s: %s", kind, day, problem)
        raise AnkerError(f"{kind} of {day}: {problem}")

    async def day(self, day: date) -> Day:
        solar = await self._query(day, "solar_production")
        return to_day(solar, await self._query(day, "solarbank"))
