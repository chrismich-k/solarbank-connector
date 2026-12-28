"""Sends the energy of an Anker Solarbank to meinSonnenstrom.

Does one run and ends, see README.md:
    python -m solarbank_connector.main
"""

import asyncio
import json
import logging
import os
import sys
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

from aiohttp import ClientSession

from solarbank_connector.anker import Anker, AnkerError
from solarbank_connector.energy import Readings
from solarbank_connector.sync import State, sync

log = logging.getLogger("solarbank_connector")


class AppError(Exception):
    pass


def send(url: str, key: str, readings: Readings) -> int:
    """Returns how many readings the app rejected."""
    body = {
        "readings": [
            {"meter": meter, "read_at": at.isoformat(), "energy_kwh": energy}
            for meter, states in readings.items()
            for at, energy in states
        ]
    }
    request = urllib.request.Request(
        f"{url}/api/device/meter-readings",
        json.dumps(body).encode(),
        {
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            answer = json.load(response)
    except urllib.error.HTTPError as e:
        raise AppError(f"HTTP {e.code} from meinSonnenstrom") from None
    except OSError as e:
        raise AppError(f"meinSonnenstrom not reached: {e}") from None
    log.info("sent: %s", answer)
    return answer["rejected"]


async def run() -> int:
    env = os.environ
    file = Path(env["STATE_DIR"]) / "state.json"
    state = State.load(file, Path(env["SEED_FILE"]))
    key = env["APP_KEY"].removeprefix("Bearer ").strip()
    async with ClientSession() as session:
        anker = Anker(
            session,
            env["ANKER_USER"],
            env["ANKER_PASSWORD"],
            env["ANKER_COUNTRY"],
        )
        await anker.connect()
        return await sync(
            state,
            datetime.now(UTC),
            anker.day,
            lambda readings: send(env["APP_URL"], key, readings),
            lambda s: s.save(file),
        )


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        rejected = asyncio.run(run())
    except (AnkerError, AppError) as e:
        log.error("%s", e)
        sys.exit(1)
    if rejected:
        log.error("the app rejected %s readings", rejected)
        sys.exit(1)


if __name__ == "__main__":
    main()
