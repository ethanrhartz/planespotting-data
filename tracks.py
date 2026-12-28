"""Reads one day of ADS-B.lol tracks and finds every airline flight in it.

The day comes as a tar file on standard input. The result has two CSV files:
flights (callsign, from, to, departure, arrival, plane) and planes (plane,
registration, type and size class as they were broadcast or listed).
"""
import collections
import csv
import gzip
import json
import math
import multiprocessing
import re
import sys
import tarfile
from pathlib import Path

HERE = Path(__file__).parent
AIRLINE_CALL = re.compile(r'^([A-Z]{3})0*(\d[A-Z0-9]*)$')
SHORTEST = 600  # Seconds in the air. Less is a test or a go-around.
SILENCE = 5400  # Seconds without a position after which a new flight starts.

_cells = collections.defaultdict(list)
for _row in csv.reader(open(HERE / 'data/airports.csv', encoding='utf-8')):
    _lat, _lon = float(_row[5]), float(_row[6])
    _cells[int(_lat // 1), int(_lon // 1)].append((_row[0], _lat, _lon))


def nearest(lat, lon, km):
    """The closest airport within [km], and its distance."""
    best, shrink = None, math.cos(math.radians(lat))
    for y in (-1, 0, 1):
        for x in (-1, 0, 1):
            for icao, a, b in _cells.get((int(lat // 1) + y, int(lon // 1) + x), ()):
                d = 111.2 * math.hypot(a - lat, (b - lon) * shrink)
                if d < km:
                    best, km = icao, d
    return best, km


def airport(point):
    """Where a flight began or ended, from its first or last position."""
    _, lat, lon, feet = point
    if feet is None:
        return '', 99
    icao, km = nearest(lat, lon, 15) if feet < 4000 else (None, 99)
    if icao is None and feet < 10500:  # Some airports are high up.
        icao, km = nearest(lat, lon, 9)
    return icao or '', round(km, 1) if icao else 99


def callsign(text):
    """'SWA0012' and 'SWA12' are the same flight. None for other planes."""
    m = AIRLINE_CALL.match(text or '')
    return m[1] + m[2] if m else None


def read(raw):
    """The flights of one plane, and the plane itself."""
    try:
        day = json.loads(gzip.decompress(raw) if raw[:2] == b'\x1f\x8b' else raw)
    except (ValueError, OSError, EOFError):
        return [], None
    start, call, last, part = day.get('timestamp', 0), None, 0, None
    parts, sizes = [], collections.Counter()
    for p in day.get('trace', ()):
        extra = p[8] if len(p) > 8 else None
        if extra:
            call = (extra.get('flight') or '').strip() or call
            if extra.get('category'):
                sizes[extra['category']] += 1
        now = start + p[0]
        if part is None or now - last > SILENCE or part[0] not in (None, call):
            part = [call, []]
            parts.append(part)
        part[0] = part[0] or call
        part[1].append((now, p[1], p[2], p[3]))
        last = now

    flights, plane = [], day.get('icao', '').lower()
    for text, points in parts:
        call = callsign(text)
        if call is None:
            continue
        hops, hop = [], None
        for p in points:
            if p[3] != 'ground':
                if hop is None:
                    hop = [p, p]
                    hops.append(hop)
                hop[1] = p
            elif hop and p[0] - hop[0][0] > SHORTEST:
                hop = None
        for a, b in hops:
            if b[0] - a[0] >= SHORTEST:
                (origin, _), (end, far) = airport(a), airport(b)
                flights.append([call, origin, end, int(a[0]), int(b[0]), plane, far])
    link(flights)
    size = sizes.most_common(1)[0][0] if sizes else ''
    return flights, [plane, day.get('r', ''), day.get('t', ''), size]


def link(flights):
    """Fills in an airport that was not seen: a plane leaves from where it
    landed before."""
    flights.sort(key=lambda f: f[3])
    seen = [(f[1], f[2]) for f in flights]
    for i in range(len(flights) - 1):
        a, b = flights[i], flights[i + 1]
        if b[3] - a[4] < 8 * 3600 and a[0] != b[0]:
            if not seen[i][1] and seen[i + 1][0] and a[6] > 50:
                a[2] = seen[i + 1][0]
            if not seen[i + 1][0] and seen[i][1]:
                b[1] = seen[i][1]


def members(stream):
    with tarfile.open(fileobj=stream, mode='r|', ignore_zeros=True) as tar:
        for m in tar:
            if m.isfile() and 'trace_full_' in m.name:
                yield tar.extractfile(m).read()


def main(flights_file, planes_file):
    count = 0
    with (
        gzip.open(flights_file, 'wt', newline='') as f,
        gzip.open(planes_file, 'wt', newline='') as p,
        multiprocessing.Pool() as pool,
    ):
        flights, planes = csv.writer(f), csv.writer(p)
        for found, plane in pool.imap_unordered(read, members(sys.stdin.buffer), 32):
            count += 1
            if found:
                flights.writerows(row[:6] for row in found)
                planes.writerow(plane)
    print(f'{count} tracks', file=sys.stderr)
    # A normal day has more than 50,000. Far fewer means a broken download.
    return 0 if count > 20000 else 1


if __name__ == '__main__':
    sys.exit(main(*sys.argv[1:]))
