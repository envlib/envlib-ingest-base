"""Mutation check of the toolkit's SOS tests (plan step 3): each mutant undoes one guarded behaviour in a scratch copy
of the toolkit, and the tests must fail against it, by the test written for it. Run from the toolkit:

    uv run python planning/boprc-orc/sos_mutants.py

Exit 1 if any mutant survives. The repo itself is never modified; the copy is checked to be the code under test.
"""

import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parents[2]
TESTS = ['envlib_ingest_base/tests/test_sos.py', 'envlib_ingest_base/tests/test_source_contract.py',
         'envlib_ingest_base/tests/test_hilltop_council.py']  # fmt: skip
P = 'envlib_ingest_base/'
MUTANTS = {
    'points read longitude first': (P + 'sos.py', "p = point(rec.get('lat'), rec.get('lon'))",
                                    "p = point(rec.get('lon'), rec.get('lat'))"),
    'a [0, 0] point kept': (P + 'sos.py', ' or (lat == 0 and lon == 0)', ''),
    "'EMPTY' read as 0": (P + 'sos.py', "        empty = res.astype(str) == EMPTY\n",
                          "        res = res.where(res.astype(str) != EMPTY, 0)\n        empty = res.astype(str) == EMPTY\n"),
    'the unit checked on the first row only': (P + 'sos.py', "for u in sorted(set(df['uom'].astype(str))):",
                                               "for u in [str(df['uom'].iloc[0])]:"),
    'resultTime read instead of time': (P + 'sos.py', "t = df['time'][~empty]", "t = df['resultTime'][~empty]"),
    'the end stamp kept on a non-final piece': (P + 'sos.py', '        if not include_end:\n            keep &= t <',
                                                '        if False:\n            keep &= t <'),
    "names cut at the first ' (' (tethys's rule)": (P + 'sos.py', "    return name[: -len(suffix)] if name and name.endswith(suffix) else name",
                                                    "    return name.split(' (')[0] if name else name"),
    'hooks ignored': (P + 'sos.py', "        hook = (hooks or {}).get('response')", '        hook = None'),
    'the cache row without the configured unit': (
        P + 'hilltop_council.py', "                if getattr(src, 'UNITS_PER_RESPONSE', False):\n",
        "                if False:\n"),
    'the unit skip for every source': (
        P + 'hilltop_council.py', "                if getattr(src, 'UNITS_PER_RESPONSE', False):\n",
        "                if getattr(src, 'UNITS_PER_RESPONSE', True):\n"),
    "_window takes the listing's end": (
        P + 'hilltop_council.py',
        "    end = now + hilltop.REQUEST_AHEAD if m['To'] is None else min(_utc(m['To'], offset), now + hilltop.REQUEST_AHEAD)",
        "    end = min(_utc(m['To'], offset), now + hilltop.REQUEST_AHEAD)"),
    "cache_record takes the listing's end": (
        P + 'hilltop.py', "    if end is None and measurement_row.get('To') is None:",
        "    if False:"),
    'quality_codes ignored': (P + 'hilltop_council.py', "'quality_code': bool(quality_codes)}", "'quality_code': True}"),
    'server_key always Hilltop': (P + 'hilltop_council.py', "    if source_kind(config) == 'sos':\n        return sos.server_key",
                                  "    if False:\n        return sos.server_key"),
    "SosAdapter's check inherited": (P + 'sos.py', '    def check(self, key, refs, now=None) -> dict:',
                                     '    def _unused_check(self, key, refs, now=None) -> dict:'),
    # the survivors both arms of review sos-adapter-code-1 found, and one per remedy
    'B: the unit factor not applied at fetch': (P + 'sos.py', "        v = num.to_numpy(dtype='float64') * float(row['factor'])",
                                                "        v = num.to_numpy(dtype='float64')"),
    "B: the cache row's factor fixed at 1": (P + 'hilltop_council.py',
                                            "                             factor=hilltop.UNITS[s['variable']][units[name]])",
                                            '                             factor=1.0)'),
    "B: the cache row takes the series' unit, not the name's": (
        P + 'hilltop_council.py', '                    m = dict(m, units=units[name], variable',
        "                    m = dict(m, units=s['units'], variable"),
    "B: ThinSOS's dedupe left on": (P + 'sos.py', 'pd.Timestamp(end), dedupe=False)', 'pd.Timestamp(end), dedupe=True)'),
    'B: _dedupe skipped': (P + 'sos.py', '        return hilltop._dedupe(t[keep], v[keep], q[keep])',
                           '        return t[keep], v[keep], q[keep], 0'),
    'B: infinite values kept': (P + 'sos.py', '        keep = np.isfinite(v)\n', '        keep = ~np.isnan(v)\n'),
    "B: the unit checked after 'EMPTY' is dropped": (
        P + 'sos.py', "        for u in sorted(set(df['uom'].astype(str))):",
        "        for u in sorted(set(df['uom'][df['result'].astype(str) != EMPTY].astype(str))):"),
    'B: a shared site name accepted as a request key': (P + 'sos.py', '        if len(ids) != 1:', '        if not ids:'),
    'B: timeout and retries not passed to ThinSOS': (
        P + 'sos.py', 'SOSish(self.base_url, timeout=self.timeout, retries=self.retries,', 'SOSish(self.base_url,'),
    "B: the estimate uses Hilltop's piece count": (
        P + 'hilltop_council.py', "        pieces = getattr(src, 'requests_for', _pieces)", '        pieces = _pieces'),
    'B: the NEMS sentence kept without quality codes': (P + 'hilltop_council.py', '    if quality_codes:\n',
                                                         '    if True:\n'),
    'A: the guard catches ModuleNotFoundError only': (
        P + 'hilltop_council.py', 'except ImportError as _e:', 'except ModuleNotFoundError as _e:'),
    "C: every piece takes the pull's start": (
        P + 'hilltop_council.py', 'config.CACHE_DIR, start=start, end=end, now=fetched)',
        'config.CACHE_DIR, start=start, end=end, now=now)'),
    'E: a unit refusal counts toward the stop': (  # refusals fall through to the counted branch
        P + 'hilltop_council.py', '        except SeriesRefused as e:  # the server answered, in another unit',
        '        except ZeroDivisionError as e:  # mutant: never'),
    'G: a clock table accepted for SOS': (P + 'sos.py', '        if self.clocks:  # a clock table', '        if False:  #'),
    "H: urllib3's errors not wrapped": (P + 'sos.py', 'FAILURES = (SOSError, urllib3.exceptions.HTTPError)',
                                        'FAILURES = (SOSError,)'),
}


def run(root):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', PYTHONPATH=str(root))
    r = subprocess.run([sys.executable, '-m', 'pytest', '-q', '-x', '-p', 'no:cacheprovider', *TESTS], cwd=root,
                       env=env, capture_output=True, text=True, timeout=300)  # fmt: skip
    lines = r.stdout.strip().splitlines()
    failed = [ln.split('::')[-1].split(' - ')[0] for ln in lines if ln.startswith('FAILED')]
    return r.returncode, (lines[-1] if lines else r.stderr[-200:]) + (f' (by {failed[0]})' if failed else '')


def copy_tree(d):
    root = pathlib.Path(d) / 'toolkit'
    shutil.copytree(REPO / 'envlib_ingest_base', root / 'envlib_ingest_base',
                    ignore=shutil.ignore_patterns('__pycache__'))  # fmt: skip
    return root


def main():
    with tempfile.TemporaryDirectory() as d:
        root = copy_tree(d)
        probe = subprocess.run([sys.executable, '-c', 'import envlib_ingest_base as m; print(m.__file__)'], cwd=root,
                               env=dict(os.environ, PYTHONPATH=str(root)), capture_output=True, text=True,
                               check=True).stdout.strip()  # fmt: skip
        if not probe.startswith(str(root)):
            sys.exit(f'the copy is not the code under test: {probe}')
        code, last = run(root)
    print(f'baseline (copy): exit {code}: {last}')
    if code != 0:
        sys.exit('the baseline must pass')
    survivors = []
    for name, (path, old, new) in MUTANTS.items():
        with tempfile.TemporaryDirectory() as d:
            root = copy_tree(d)
            f = root / path
            text = f.read_text()
            if text.count(old) != 1:
                sys.exit(f'mutant {name!r}: its text occurs {text.count(old)} times in {path}')
            f.write_text(text.replace(old, new))
            code, last = run(root)
        verdict = 'killed' if code != 0 else 'SURVIVED'
        if code == 0:
            survivors.append(name)
        print(f'{verdict:8s} {name}: {last}')
    print(f'{len(MUTANTS) - len(survivors)} of {len(MUTANTS)} mutants killed')
    sys.exit(1 if survivors else 0)


if __name__ == '__main__':
    main()
