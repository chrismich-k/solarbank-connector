"""Sends the energy of an Anker Solarbank to meinSonnenstrom.

Does one run and ends, see README.md:
    python -m solarbank_connector.main
"""

import asyncio
import logging
import os
import sys
from datetime import UTC, date, datetime

from aiohttp import ClientSession

from solarbank_connector.anker import Anker, AnkerError
from solarbank_connector.app import App, AppError
from solarbank_connector.sync import NoStart, sync

log = logging.getLogger("solarbank_connector")


async def run() -> int:
    env = os.environ
    start = env.get("START_DATE")
    async with ClientSession() as session:
        anker = Anker(
            session,
            env["ANKER_USER"],
            env["ANKER_PASSWORD"],
            env["ANKER_COUNTRY"],
        )
        await anker.connect()
        return await sync(
            App(env["APP_URL"], env["APP_KEY"]),
            datetime.now(UTC),
            anker.day,
            date.fromisoformat(start) if start else None,
        )


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        rejected = asyncio.run(run())
    except (AnkerError, AppError, NoStart) as e:
        log.error("%s", e)
        sys.exit(1)
    if rejected:
        log.error("the app rejected %s readings", rejected)
        sys.exit(1)


if __name__ == "__main__":
    main()
