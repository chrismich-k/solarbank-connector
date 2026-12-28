# solarbank-connector

Reads an Anker SOLIX Solarbank from the Anker cloud and sends production,
battery charge and battery discharge to meinSonnenstrom.

You run it yourself, on your own device. Your Anker credentials stay there:
meinSonnenstrom only gets the readings, with a device key that belongs to
your PV system.

> **Unofficial.** This project is not affiliated with or endorsed by Anker.
> Anker offers no official API for this; the connector uses
> [anker-solix-api](https://github.com/thomluther/anker-solix-api), pinned to
> a tested commit, and may stop working at any time. Anker's terms of use
> restrict automated data collection and sharing accounts. Read them and
> decide for yourself whether to use the connector; Anker may suspend
> accounts.

## Supported devices

| Device | |
| --- | --- |
| Solarbank E1600 (Gen 1, A17C0) | tested |
| all others | not tested, values may have another meaning |

The account must see exactly one system with one device.

## Usage

Every start does one run and ends: it asks meinSonnenstrom for the last
readings, fetches everything since then from Anker and sends it. When and how
often it runs is up to you.

1. In meinSonnenstrom, create a device key for your PV system.
2. Put the variables below into a file `.env` that only you can read.
3. Start it:

       docker run --rm --env-file .env \
         ghcr.io/chrismich-k/solarbank-connector:<version>

| Variable | |
| --- | --- |
| `ANKER_USER`, `ANKER_PASSWORD`, `ANKER_COUNTRY` | Anker account, country as `DE`; best a second one the system is shared with |
| `APP_URL` | meinSonnenstrom, e.g. `https://example.org` |
| `APP_KEY` | device key of the PV system (`msk_...`) |
| `START_DATE` | only for the first run: first day to load, e.g. `2026-01-01`; the meters start at zero there |

A long history takes a while: about 15 seconds per day, one and a half hours
per year. It can be interrupted, the next run continues.

The connector stores nothing itself. To log in at Anker less often, keep its
login in a volume: `-v solarbank-cache:/cache`.

Send these three meters from one source only, and do not start two runs at
once: the connector continues from whatever reading is the last one.

The exit code is 1 if Anker or the app cannot be reached or the app rejects
readings. The next run catches up.

## How it works

- `anker.py`: everything specific to Anker. Turns the answers of the cloud
  into a `Day`: 20-minute curves and totals. Two queries per day, as the
  cloud allows about ten per minute. Support for other devices starts here.
- `energy.py`: spreads the day's totals over the curves, as counters
- `app.py`: gets the last readings from meinSonnenstrom and sends new ones
- `sync.py`: finishes all days since the last readings, then sends today up
  to the last complete 20 minutes. A day is finished from 2:00 on.

Days and times are those of Europe/Berlin.

The app never changes a stored reading. If a day has some already, the rest
of its energy is spread over the rest of the curve, so the day's total is
right. Gaps before the last reading are not filled.

## Development

    uv sync
    uv run ruff format . && uv run ruff check . && uv run ty check
    uv run pytest

Commits on `main` (squash merges: the PR's title) follow
[Conventional Commits](https://www.conventionalcommits.org). release-please
collects them in a release PR; merging it tags the version and publishes the
image.

## License

Apache 2.0, see LICENSE.
