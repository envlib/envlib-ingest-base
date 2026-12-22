"""Build the SOS test fixtures from a probe of ORC's 52North server (2026-12-20; envlib-ingest-base
`planning/boprc-orc/`).

    python make_fixtures.py PROBE_DIR

PROBE_DIR holds `orc-availability.json` (the listing, one row per offering, as the probe saved it), `orc-foi.json` (the
features as served) and `orc/<quoted offering>.json` (each offering's readings as served, `[[stamp, value], ...]`).

Written here: `availability.json` (the listing entries in the served shape; the probe did not save `formatDescriptor`,
which ThinSOS does not read), `foi.json` (the features as served) and `series.json` (each offering's served readings in
2026-11-28 00:00 .. 2026-12-02 00:00 UTC, `'EMPTY'` markers included). The window holds two flow markers (EM525, EM462)
and two rain markers (GT187, EM759). One entry is not ORC's: an offering `Rainfall.Master@WM0419`, added so that a
listed site whose feature is served at `[0, 0]` (ORC's WM0419 is) is in the listing.
"""

import json
import pathlib
import sys
import urllib.parse

HERE = pathlib.Path(__file__).parent
A, B = '2026-11-28T00:00:00', '2026-12-02T00:00:00'
OFFERINGS = ('Discharge.Master@EM525', 'Discharge.Master@EM462', 'Discharge.Hydrotel.NIWA@EM287',
             'Rainfall.Master@GT187', 'Rainfall.Master@EM759')  # fmt: skip
ZERO_POINT = 'WM0419'


def main(probe):
    probe = pathlib.Path(probe)
    listing = {x['offering']: x for x in json.loads((probe / 'orc-availability.json').read_text())}
    entries = [{'featureOfInterest': listing[o]['foi'], 'observedProperty': listing[o]['observed_property'],
                'offering': o, 'phenomenonTime': [listing[o]['from_'], listing[o]['to']],
                'procedure': listing[o]['procedure']} for o in OFFERINGS]  # fmt: skip
    entries.append({'featureOfInterest': ZERO_POINT, 'observedProperty': 'Rainfall',
                    'offering': f'Rainfall.Master@{ZERO_POINT}', 'phenomenonTime': [A + '.000Z', B + '.000Z'],
                    'procedure': 'Environmental_Monitoring'})  # fmt: skip
    (HERE / 'availability.json').write_text(json.dumps({'dataAvailability': entries}, indent=1))

    ids = {o.split('@')[1] for o in OFFERINGS} | {ZERO_POINT}
    feats = [f for f in json.loads((probe / 'orc-foi.json').read_text()) if f['identifier'] in ids]
    (HERE / 'foi.json').write_text(json.dumps({'featureOfInterest': sorted(feats, key=lambda f: f['identifier'])},
                                              indent=1))  # fmt: skip

    series = {}
    for o in OFFERINGS:
        served = json.loads((probe / 'orc' / f'{urllib.parse.quote(o, safe="")}.json').read_text())
        series[o] = [[t, v] for t, v in served if A <= t[:19] < B]
    (HERE / 'series.json').write_text(json.dumps(series))
    print({o: len(s) for o, s in series.items()})  # noqa: T201 - the script's report


if __name__ == '__main__':
    main(sys.argv[1])
