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

Every start does one run and ends: it fetches everything since the last run
and sends it. When and how often it runs is up to you.

    docker run --rm --env-file .env \
      -v solarbank-state:/state -v ./seed.json:/seed.json:ro \
      ghcr.io/chrismich-k/solarbank-connector:<version>

Set `SEED_FILE=/seed.json` and the Anker and app variables in `.env`. The
container runs as user `nobody` (65534); a directory of your own mounted at
`/state` must be writable for it. Never start two runs at once, or one state from two places:
they would send different readings.

| Variable | |
| --- | --- |
| `ANKER_USER`, `ANKER_PASSWORD`, `ANKER_COUNTRY` | Anker account, country as `DE`; best a second one the system is shared with |
| `APP_URL` | meinSonnenstrom, without a trailing slash |
| `APP_KEY` | device key of the PV system (`msk_...`) |
| `STATE_DIR` | directory that survives the runs; `/state` in the image |
| `SEED_FILE` | state to start from while there is none, e.g. `/seed.json` |
| `TMPDIR` | keeps the Anker login between the runs; `/state` in the image |

The exit code is 1 if Anker or the app cannot be reached or the app rejects
readings. The next run catches up.

## How it works

- `anker.py`: everything specific to Anker. Turns the answers of the cloud
  into a `Day`: 20-minute curves and totals. Two queries per day, as the
  cloud allows about ten per minute. Support for other devices starts here.
- `energy.py`: spreads the day's totals over the curves, as counters
- `sync.py`: finishes all days since the last run, then sends today up to
  the last complete 20 minutes. A day is finished from 2:00 on.
- `main.py`: settings and the upload

Days and times are those of Europe/Berlin.

The app never changes a stored reading, so every run continues from what was
sent before. That is kept in `$STATE_DIR/state.json`. If it is lost, the days
since the seed are calculated again: readings that were sent during a day may
then differ, and the app rejects those.

The seed has the same format. To start at zero with a day:

    {"day": "2026-01-01", "sent": {},
     "total": {"production": 0, "battery_charge": 0, "battery_discharge": 0},
     "last": {"production": 0, "battery_charge": 0, "battery_discharge": 0}}

## Development

    uv sync
    uv run ruff format . && uv run ruff check . && uv run ty check
    uv run pytest

A tag `v1.2.3` builds and publishes the image `1.2.3`.

## License

Apache 2.0, see LICENSE.
