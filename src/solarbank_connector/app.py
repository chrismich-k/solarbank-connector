"""Sends readings to meinSonnenstrom and asks it for the last ones."""

import json
import logging
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from typing import Any

from solarbank_connector.energy import Readings

log = logging.getLogger(__name__)

type LastReadings = dict[str, tuple[datetime, float]]  # by meter


class AppError(Exception):
    pass


class App:
    def __init__(self, url: str, key: str):
        self._url = f"{url.rstrip('/')}/api/device/meter-readings"
        self._key = key.removeprefix("Bearer ").strip()

    def _request(self, path: str = "", body: Any = None) -> Any:
        request = urllib.request.Request(
            self._url + path,
            None if body is None else json.dumps(body).encode(),
            {
                "Authorization": f"Bearer {self._key}",
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                return json.load(response)
        except urllib.error.HTTPError as e:
            hint = " (is APP_KEY right?)" if e.code == 401 else ""
            raise AppError(
                f"HTTP {e.code} from meinSonnenstrom{hint}"
            ) from None
        except OSError as e:
            raise AppError(f"meinSonnenstrom not reached: {e}") from None

    def last(self, until: datetime | None = None) -> LastReadings:
        """The newest reading of each meter that has one."""
        path = "/last"
        if until:
            path += "?" + urllib.parse.urlencode({"until": until.isoformat()})
        return {
            r["meter"]: (datetime.fromisoformat(r["read_at"]), r["energy_kwh"])
            for r in self._request(path)
        }

    def send(self, readings: Readings) -> int:
        """Returns how many readings the app rejected."""
        answer = self._request(
            body={
                "readings": [
                    {
                        "meter": meter,
                        "read_at": at.isoformat(),
                        "energy_kwh": energy,
                    }
                    for meter, states in readings.items()
                    for at, energy in states
                ]
            }
        )
        log.info("sent: %s", answer)
        return answer["rejected"]
