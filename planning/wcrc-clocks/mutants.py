"""The 0.14.0 clock tests against their mutants (plan wcrc-clocks, step 4). Each mutant is one planned defect applied to
a copy of the package; the suite's clock tests (and the whole suite, for the runner mutant) must fail against each.
Run from envlib-ingest-base: `PYTHONDONTWRITEBYTECODE=1 uv run python planning/wcrc-clocks/mutants.py`."""

import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
PKG = ROOT / 'envlib_ingest_base'
TESTS = ['envlib_ingest_base/tests/test_clocks.py']

MUTANTS = {  # name: (file, old, new)
    'entry boundary exclusive': ('hilltop.py', 'm = (server >= s) & (server < nxt)', 'm = (server > s) & (server < nxt)'),
    'repeated hour kept': ('hilltop.py', "ambiguous='NaT'", 'ambiguous=True'),
    'dropped before the first entry': ('hilltop.py', '    out = t.copy()\n    starts',
                                       "    out = t.copy()\n    out[server < entries[0][0]] = np.datetime64('NaT', 'us')\n    starts"),
    'record trims before correcting': (
        'hilltop.py',
        '        t, v, q = self._true_times(ref, t, v, q)  # on true UTC first, then trimmed, as `fetch`\n',
        ''),
    'request start not shifted': ('hilltop.py', 'start + lo,', 'start,'),
    'cache window ends at now': ('hilltop.py', '                  now + REQUEST_AHEAD)  # fmt: skip', '                  now)  # fmt: skip'),
    'only the future readings dropped': ('hilltop.py', '                return _empty_piece()[:3]\n',
                                         '                t, v, q = t[~future], v[~future], q[~future]\n'),
    'zero exemption on every series': (
        'hilltop.py', 'heartbeat = future & (v == 0) if self._early_heartbeats(key, ref) else np.zeros(t.size, bool)',
        'heartbeat = future & (v == 0)'),
    'zero exemption on every event series (code-1 finding 4)': (
        'hilltop.py', "return self.series[key].get('logging') == 'events' and str(ref) in self.early_heartbeats",
        "return self.series[key].get('logging') == 'events'"),
    'no future alarm in check': ('hilltop.py',
                                 'elif to is not None and now + FUTURE_TOLERANCE < to <= now + MAX_CLOCK_LEAD:',
                                 'elif False:'),
    'check alarms on a named heartbeat site': ('hilltop.py', '            if self._early_heartbeats(key, ref):  #',
                                               '            if False:  #'),
    'record has no future rule (code-1 finding 3)': ('hilltop.py', '        if ahead is not None:  # the fetch withholds',
                                                      '        if False:  # the fetch withholds'),
    'heartbeat zeros not ignored in record': ('hilltop.py', '        if ignore_zeros:\n            bad &= v != 0\n', ''),
    'make_adapter drops the table (code-1 finding 5)': ('hilltop_council.py',
                                                        "clocks=getattr(config, 'SITE_CLOCKS', None),", 'clocks=None,'),
    'make_adapter drops the named heartbeats': ('hilltop_council.py',
                                                "early_heartbeats=getattr(config, 'EARLY_HEARTBEATS', ()))",
                                                'early_heartbeats=())'),
    'cache command window ends at now (code-1 finding 5)': ('hilltop_council.py',
                                                            "end = min(_utc(m['To'], offset), now + hilltop.REQUEST_AHEAD)",
                                                            "end = min(_utc(m['To'], offset), now)"),
    'a zoned stamp accepted (code-1 finding 7)': ('hilltop.py', 'if ts is None or pd.isna(ts) or ts.tz is not None:',
                                                  'if ts is None or pd.isna(ts):'),
    'no upper bound on the check\'s lead': ('hilltop.py', 'now + FUTURE_TOLERANCE < to <= now + MAX_CLOCK_LEAD:',
                                            'now + FUTURE_TOLERANCE < to:'),
    'no clock config problem': ('hilltop.py', 'if self.clocks and key == next(iter(self.series)):', 'if False:'),
    'no drain after the dataset loop': ('runner.py',
                                        '    _raise_adapter_alarms(adapter)  # 0.14.0: alarms raised while fetching',
                                        '    pass  # mutant'),
}


def run(tmp, files):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', PYTHONPATH=str(tmp))
    r = subprocess.run([sys.executable, '-m', 'pytest', '-q', '-x', '-p', 'no:cacheprovider', *files], cwd=tmp,
                       env=env, capture_output=True, text=True, timeout=600)  # fmt: skip
    return r.returncode, (r.stdout.strip().splitlines() or [''])[-1]


def main():
    ok = True
    with tempfile.TemporaryDirectory() as d:
        tmp = pathlib.Path(d)
        clean = tmp / 'clean'
        shutil.copytree(PKG, clean / 'envlib_ingest_base', ignore=shutil.ignore_patterns('__pycache__'))
        code, last = run(clean, TESTS)
        print(f'unmutated: exit {code}: {last}')
        ok &= code == 0
        for name, (f, old, new) in MUTANTS.items():
            m = tmp / name.replace(' ', '_')
            shutil.copytree(clean, m)
            p = m / 'envlib_ingest_base' / f
            s = p.read_text()
            if s.count(old) != 1:
                print(f'  {name}: the mutation site matches {s.count(old)} times: FIX THE HARNESS')
                ok = False
                continue
            p.write_text(s.replace(old, new))
            code, last = run(m, TESTS)
            caught = code != 0
            ok &= caught
            print(f'  {"caught " if caught else "SURVIVED"} {name}: {last}')
    print('ALL CAUGHT' if ok else 'NOT ALL CAUGHT')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
