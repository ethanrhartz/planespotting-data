#!/usr/bin/env bash
# Reads the days that are missing and makes the lists again.
# Usage: update.sh FOLDER. The folder keeps the last days and the lists.
set -uo pipefail
cd "$(dirname "$0")"
folder=$1
keep=${KEEP:-15}   # Two weeks, because flight numbers differ by weekday.
most=${MOST:-15}   # The most days to read in one run.
mkdir -p "$folder/days"

new=0
for ago in $(seq 1 "$keep"); do
  day=$(date -u -d "$ago days ago" +%F)
  [ -s "$folder/days/$day.planes.csv.gz" ] && continue
  [ "$new" -ge "$most" ] && break
  tag="v${day//-/.}-planes-readsb-prod-0"
  url="https://github.com/adsblol/globe_history_${day%%-*}/releases/download/$tag/$tag.tar"
  if ! curl -sfIL --retry 3 -o /dev/null "$url.aa"; then
    echo "$day is not online."
    continue
  fi
  echo "Reading $day"
  work=$(mktemp -d)
  # A part is only passed on when it is complete.
  if (
    for part in aa ab ac ad; do
      curl -sfL --retry 5 --retry-all-errors -o "$work/part" "$url.$part" || break
      cat "$work/part"
    done
  ) | python3 tracks.py "$work/flights" "$work/planes"; then
    mv "$work/flights" "$folder/days/$day.flights.csv.gz"
    mv "$work/planes" "$folder/days/$day.planes.csv.gz"
    new=$((new + 1))
  else
    echo "$day could not be read."
  fi
  rm -r "$work"
done

# Days that are too old.
oldest=$(date -u -d "$keep days ago" +%F)
for file in "$folder"/days/*.csv.gz; do
  name=$(basename "$file")
  [[ "${name:0:10}" < "$oldest" ]] && rm "$file"
done

# Without the newest copies, the lists are made from the ones before.
get() {
  curl -sfL --max-time 300 --retry 2 -A 'Mozilla/5.0 (planespotting-data)' -o "$1.part" "$2" &&
    python3 -m zipfile -t "$1.part" >/dev/null && mv "$1.part" "$1" || echo "$2 could not be read."
  rm -f "$1.part"
}
if [ "$new" -gt 0 ] || [ ! -s "$folder/routes.csv" ] || [ "${AGAIN:-}" = true ]; then
  get "$folder/aircraft.zip" https://raw.githubusercontent.com/Mictronics/aircraft-database/main/icao24plus.zip
  [ "${REGISTRY:-true}" = true ] &&
    get "$folder/registry.zip" https://registry.faa.gov/database/ReleasableAircraft.zip
  python3 lists.py "$folder"
fi
