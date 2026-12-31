# planespotting-data

Small lists that a plane spotting app downloads once a day. A script makes them
from public data every night. They are on the
[lists branch](../../tree/lists).

| List | What is in it |
| --- | --- |
| `routes.csv` | The airports each airline flight number really flew between in the last two weeks |
| `types.csv` | Plane types that are missing or wrong in the live data |
| `fleets.csv` | The plane types each airline was seen flying |
| `partners.csv` | Which larger airline a regional airline flies for, by flight number or plane |
| `charters.csv` | Operators, such as charter companies, and flight numbers that hardly ever fly the same route again |

Routes are worked out from where planes took off and landed. They can be wrong
or missing, so do not use them for real flying.

## How it works

`update.sh` downloads the new days, `tracks.py` finds the flights in them and
`lists.py` makes the lists. `.github/workflows/daily.yml` runs this every day.

## Sources and licenses

- Tracks: [ADS-B.lol](https://www.adsb.lol/), Open Database License (ODbL) 1.0
- Plane types: [Mictronics aircraft database](https://github.com/Mictronics/aircraft-database), Open Data Commons Attribution License (ODC-By) 1.0
- US planes: [FAA aircraft registry](https://www.faa.gov/licenses_certificates/aircraft_certification/aircraft_registry/releasable_aircraft_download), public data
- Airports and airline codes in `data`: [standing-data](https://github.com/vradarserver/standing-data), CC0

The lists are made from ADS-B.lol data, so they are available under the
[Open Database License 1.0](https://opendatacommons.org/licenses/odbl/1-0/).
Please credit ADS-B.lol and its contributors.

This project is not affiliated with any airline, the FAA or ADS-B.lol.
