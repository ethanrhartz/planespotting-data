"""Makes the lists for the app from the days that tracks.py has read.

routes.csv    every route a flight number really flew in the last days
types.csv     plane types that are missing or wrong in the live data
fleets.csv    the types each airline was seen flying
partners.csv  which airline a regional airline flies for
charters.csv  operators and flight numbers without a fixed route
"""
import collections
import csv
import datetime
import gzip
import io
import json
import re
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).parent

# Flight numbers that each partner uses, found from the airports they serve.
# They only have to be roughly right: the planes correct them every day.
BLOCKS = {
    'SKW': [(3000, 3499, 'AS'), (3500, 4599, 'DL'), (4600, 4899, 'UA'),
            (4900, 4999, 'AA'), (5000, 6099, 'UA'), (6100, 6599, 'AA')],
    'RPA': [(3400, 3799, 'UA'), (4300, 4899, 'AA'), (5500, 5899, 'DL')],
}


def rows(path):
    with gzip.open(path, 'rt', newline='') as f:
        yield from csv.reader(f)


def routes(days, airlines):
    """'UAL1234,KPHX-KDEN/0/735': flown last on the newest day, off the ground
    at about minute 735 of the day in UTC. A number with one route has no
    time, because the app needs it only to choose."""
    newest = max(days)
    legs = collections.defaultdict(lambda: collections.defaultdict(list))
    for day, path in days.items():
        ago = (newest - day).days
        for call, a, b, start, _, _ in rows(path):
            if a and b and a != b and call[:3] in airlines:
                legs[call][a, b].append((ago, int(start)))
    for call in sorted(legs):
        found = []
        for (a, b), flown in legs[call].items():
            ago, start = min(flown)
            when = f'/{start % 86400 // 600 * 10}' if len(legs[call]) > 1 else ''
            found.append((ago, f'{a}-{b}/{ago}{when}'))
        yield call + ',' + ' '.join(text for _, text in sorted(found))


def charters(days, airlines):
    """'JTL' for an operator whose flight numbers hardly ever fly the same
    route again, such as a charter company, and 'UAL2901' for one such number
    of an airline. Their next flight cannot be known from the last ones."""
    seen = collections.defaultdict(lambda: collections.defaultdict(set))
    for day, path in days.items():
        for call, a, b, *_ in rows(path):
            if a and b and a != b and call[:3] in airlines:
                seen[call][a, b].add(day)
    flights, again = collections.Counter(), collections.Counter()
    for call, legs in seen.items():
        for when in legs.values():
            flights[call[:3]] += len(when)
            if len(when) > 1:
                again[call[:3]] += len(when)
    without = {code for code, n in flights.items() if again[code] / n < 0.4}
    yield from sorted(without)
    for call, legs in sorted(seen.items()):
        if call[:3] not in without and len(legs) >= 4:
            if all(len(when) == 1 for when in legs.values()):
                yield call


def planes(files):
    """Registration, listed type and size class, the newest day last."""
    found = {}
    for path in files:
        for plane, reg, kind, size in rows(path):
            old = found.get(plane, ('', '', ''))
            found[plane] = (reg or old[0], kind or old[1], size or old[2])
    return found


def database(path):
    """Mictronics' aircraft database: plane -> (registration, type)."""
    if not path.exists():
        return {}
    with zipfile.ZipFile(path) as z:
        text = z.read('icao24plus.txt').decode('utf-8', 'replace')
    cells = (line.split('\t') for line in text.splitlines())
    return {c[0].lower(): (c[1], c[2].strip()) for c in cells if len(c) > 2 and c[2].strip()}


def registry(path):
    """The FAA's registry: plane -> its model code. A small copy is kept for
    the days when the registry cannot be reached."""
    copy = path.with_suffix('.csv.gz')
    if not path.exists():
        return dict(rows(copy)) if copy.exists() else {}
    with zipfile.ZipFile(path) as z, z.open('MASTER.txt') as f:
        table = csv.DictReader(io.TextIOWrapper(f, 'utf-8-sig', 'replace'))
        models = {
            row['MODE S CODE HEX'].strip().lower(): row['MFR MDL CODE'].strip()
            for row in table
            if (row.get('MODE S CODE HEX') or '').strip()
        }
    with gzip.open(copy, 'wt', newline='') as f:
        csv.writer(f).writerows(sorted(models.items()))
    return models


def by_model(models, db):
    """The type nearly all planes of a registered model have. One plane that
    says something else is a mistake in the database."""
    votes = collections.defaultdict(collections.Counter)
    for plane, model in models.items():
        if plane in db:
            votes[model][db[plane][1]] += 1
    sure = {}
    for model, count in votes.items():
        kind, n = count.most_common(1)[0]
        if n >= 5 and n >= 0.8 * count.total():
            sure[model] = kind
    return sure


def types(seen, db, models):
    """The best known type of each plane, and those the app has to be told."""
    model_type = by_model(models, db)
    best, sources = {}, {}
    for plane, (_, listed, _) in seen.items():
        votes = [
            model_type.get(models.get(plane)),
            db.get(plane, ('', ''))[1],
            listed,
        ]
        votes = [v for v in votes if v]
        if votes:
            best[plane], sources[plane] = votes[0], votes.count(votes[0])
    # The size class that planes of a type send.
    sizes = collections.defaultdict(collections.Counter)
    for plane, kind in best.items():
        if seen[plane][2] not in ('', 'A0'):
            sizes[kind][seen[plane][2]] += 1
    usual = {k: c.most_common(1)[0][0] for k, c in sizes.items() if c.total() >= 5}
    tell = {
        plane: kind
        for plane, kind in best.items()
        if kind != seen[plane][1]
        # A right type with a wrong size class, so that the app trusts it.
        or sources[plane] > 1 and seen[plane][2] not in ('', 'A0', usual.get(kind))
    }
    return best, tell, usual, sources


def owners(days, airlines):
    """The airline each plane flew for most."""
    count = collections.defaultdict(collections.Counter)
    for path in days.values():
        for call, *_, plane in rows(path):
            if call[:3] in airlines:
                count[plane][call[:3]] += 1
    return {plane: c.most_common(1)[0][0] for plane, c in count.items()}


def partners(days):
    """Lines 'SKW,3000,3499,AS' for flight numbers and 'SKW,a24082,DL' for
    planes that nearly always fly for one partner."""
    def block(code, number):
        return next((p for a, b, p in BLOCKS[code] if a <= number <= b), None)

    flights = collections.defaultdict(list)
    for path in days.values():
        for call, *_, plane in rows(path):
            if call[:3] in BLOCKS and call[3:].isdigit():
                flights[call[:3]].append((int(call[3:]), plane))
    for code in sorted(BLOCKS):
        by_plane = collections.defaultdict(collections.Counter)
        for number, plane in flights[code]:
            if partner := block(code, number):
                by_plane[plane][partner] += 1
        steady = {}
        for plane, count in by_plane.items():
            partner, n = count.most_common(1)[0]
            if n >= 5 and n >= 0.9 * count.total():
                steady[plane] = partner
        # A hundred numbers at a time: which planes fly them now?
        now = collections.defaultdict(collections.Counter)
        for number, plane in flights[code]:
            if plane in steady:
                now[number // 100][steady[plane]] += 1
        spans = []
        for hundred in range(100):
            count = now[hundred]
            partner = block(code, hundred * 100)
            if count.total() >= 10:
                top, n = count.most_common(1)[0]
                partner = top if n >= 0.8 * count.total() else None
            if partner is None:
                continue
            if spans and spans[-1][1] == hundred * 100 - 1 and spans[-1][2] == partner:
                spans[-1][1] += 100
            else:
                spans.append([hundred * 100, hundred * 100 + 99, partner])
        for a, b, partner in spans:
            yield f'{code},{a},{b},{partner}'
        for plane, partner in sorted(steady.items()):
            yield f'{code},{plane},{partner}'


def main(folder):
    folder = Path(folder)
    days = {
        datetime.date.fromisoformat(re.sub(r'\..*', '', p.name)): p
        for p in sorted((folder / 'days').glob('*.flights.csv.gz'))
    }
    if not days:
        sys.exit('No days to read.')
    airlines = set((HERE / 'data/airlines.txt').read_text().split())
    newest = max(days)
    seen = planes(sorted((folder / 'days').glob('*.planes.csv.gz')))
    flown_by = owners(days, airlines)
    seen = {plane: seen[plane] for plane in flown_by if plane in seen}
    db = database(folder / 'aircraft.zip')
    models = registry(folder / 'registry.zip')
    best, tell, usual, sources = types(seen, db, models)

    # One plane of a type in a large fleet, known from one source only, is more
    # likely a mistake than a new type.
    count = collections.defaultdict(collections.Counter)
    sure = set()
    for plane, kind in best.items():
        if seen[plane][2] in ('', 'A0', usual.get(kind)) or plane in tell:
            count[flown_by[plane]][kind] += 1
            if sources[plane] > 1:
                sure.add((flown_by[plane], kind))
    fleets = {
        airline: [
            kind for kind, n in kinds.items()
            if n > 1 or kinds.total() < 30 or (airline, kind) in sure
        ]
        for airline, kinds in count.items()
    }

    out = {
        'routes.csv': list(routes(days, airlines)),
        'types.csv': [f'{p},{k}' for p, k in sorted(tell.items())],
        'fleets.csv': [f'{a},{" ".join(sorted(f))}' for a, f in sorted(fleets.items())],
        'partners.csv': list(partners(days)),
        'charters.csv': list(charters(days, airlines)),
    }
    # A list that is suddenly tiny is a mistake. The old ones stay online.
    known = [line for line in out['charters.csv'] if len(line) == 3]
    if (len(out['routes.csv']) < 20000 or len(out['partners.csv']) < 100
            or not 100 < len(known) < 1500 or {'AAL', 'DAL', 'SWA', 'UAL'} & set(known)):
        sys.exit(f'Too short: { {k: len(v) for k, v in out.items()} }')
    for name, lines in out.items():
        head = f'#{newest}\n'
        (folder / name).write_text(head + '\n'.join(lines) + '\n', encoding='utf-8')
    info = {
        'newest day': str(newest),
        'days': len(days),
        'planes in the aircraft database': len(db),
        'planes in the FAA registry': len(models),
        'lines': {k: len(v) for k, v in out.items()},
    }
    (folder / 'info.json').write_text(json.dumps(info, indent=2) + '\n')
    print(json.dumps(info, indent=2))


if __name__ == '__main__':
    main(sys.argv[1])
