"""Mutation check of ThinSOS 0.2.0's offline tests (plan step 0): each mutant undoes one change in a scratch copy of
the checkout, and the tests must fail against it. Run in the toolkit's environment:

    uv run --project ~/git/envlib-repos/ingest/envlib-ingest-base python thinsos_mutants.py ~/git/ThinSOS

Exit 1 if any mutant survives. The checkout itself is never modified.
"""

import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

MUTANTS = {
    'single: time from the answer time': (
        "obs_dict1.update({'time': pt, ", "obs_dict1.update({'time': obs_dict1['resultTime'], "),
    'bulk: time from the answer time': (
        "new_dict1.update({'time': v[0], ", "new_dict1.update({'time': obs_dict1['resultTime'], "),
    'stamps: no Z check': ("    if bad.any():\n        msg = f'{int(bad.sum())} stamp(s)",
                           "    if False:\n        msg = f'{int(bad.sum())} stamp(s)"),
    'dates: an aware date not converted': ("        ts = ts.tz_convert('UTC').tz_localize(None)",
                                           "        ts = ts.tz_localize(None)"),
    'dates: any type accepted': ("    if not isinstance(d, (str, pd.Timestamp, datetime.datetime, np.datetime64)):",
                                 "    if False:"),
    'dates: one date alone accepted': ("        if (from_date is None) != (to_date is None):",
                                       "        if False:"),
    'listing: required even with both dates': (
        "        if from_date is None:\n            da1 = self.data_availability",
        "        if True:\n            da1 = self.data_availability"),
    'long window: the 0.1.2 date_range': (
        "            while edges[-1] + WINDOW_STEP < to_date1:\n                edges.append(edges[-1] + WINDOW_STEP)\n"
        "        edges.append(to_date1)\n\n        df_list = []\n        for from1, to1 in zip(",
        "            edges = list(pd.date_range(from_date1, to_date1, freq='60M'))\n"
        "        edges.append(to_date1)\n\n        df_list = []\n        for from1, to1 in zip("),
    'errors: no status check': ("    if resp.status != 200:\n        raise SOSError(f'HTTP",
                                "    if False:\n        raise SOSError(f'HTTP"),
    'errors: no key check': ("    if not isinstance(js, dict) or key not in js:", "    if False:"),
    'dedupe: always on': ("            if dedupe:\n                big_df = big_df.drop_duplicates('time')",
                          "            big_df = big_df.drop_duplicates('time')"),
    'session: timeout and retries not passed': ("self._session = session(max_attempts=retries, timeout=timeout)\n"
                                                "        self.data_availability = self.get_data_availability()\n\n"
                                                "    def _get",
                                                "self._session = session()\n"
                                                "        self.data_availability = self.get_data_availability()\n\n"
                                                "    def _get"),
    'session: response hook not called': ("        if self.on_response is not None:\n            self.on_response(resp)",
                                          "        pass"),
    'shapes: decided by the first observation': (
        "        if isinstance(res, dict) and 'values' in res:",
        "        if 'values' in obs_list[0]['result']:"),
    'shapes: neither shape read as single': (
        "        elif isinstance(res, dict) and 'value' in res:", "        elif True:"),
    # review sos-adapter-code-1's remedies
    'SOS class: dedupe on phenomenonTime (D)': (
        "            big_df = big_df1.drop_duplicates('time')",
        "            big_df = big_df1.drop_duplicates('phenomenonTime' if 'phenomenonTime' in big_df1 else 'time')"),
    'a feature without geometry stops the list (F)': (
        "    coords = geom.get('coordinates') if isinstance(geom, dict) else None", "    coords = geom['coordinates']"),
    'a listing entry without a range stops the listing (F)': (
        "        ranges = [pt if isinstance(pt, (list, tuple)) and len(pt) == 2 else [None, None] for pt in "
        "df1['phenomenonTime']]",
        "        ranges = list(df1['phenomenonTime'])"),
    'Retry-After honoured (H)': ('        respect_retry_after_header=False,', '        respect_retry_after_header=True,'),
    'SOSError not a ValueError (I)': ('class SOSError(ValueError):', 'class SOSError(RuntimeError):'),
    'dedupe positional (I)': ('def get_observation(self, offering, from_date=None, to_date=None, *, dedupe=True):',
                              'def get_observation(self, offering, from_date=None, to_date=None, dedupe=True):'),
}


def run(checkout):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', PYTHONPATH=str(checkout))
    r = subprocess.run([sys.executable, '-m', 'pytest', '-q', '-x', '-p', 'no:cacheprovider', 'thinsos/tests'],
                       cwd=checkout, env=env, capture_output=True, text=True, timeout=120)
    lines = r.stdout.strip().splitlines()
    if not lines:
        return r.returncode, r.stderr[-200:]
    failed = [ln.split('::')[-1].split(' - ')[0] for ln in lines if ln.startswith('FAILED')]
    return r.returncode, lines[-1] + (f' (by {failed[0]})' if failed else '')


def main(repo):
    repo = pathlib.Path(repo).expanduser()
    code, last = run(repo)
    print(f'baseline: exit {code}: {last}')
    if code != 0:
        sys.exit('the baseline must pass')
    survivors = []
    for name, (old, new) in MUTANTS.items():
        with tempfile.TemporaryDirectory() as d:
            copy = pathlib.Path(d) / 'ThinSOS'
            shutil.copytree(repo, copy, ignore=shutil.ignore_patterns('.git', '__pycache__', '.venv'))
            core = copy / 'thinsos' / 'core.py'
            text = core.read_text()
            if text.count(old) != 1:
                sys.exit(f'mutant {name!r}: its text occurs {text.count(old)} times')
            core.write_text(text.replace(old, new))
            code, last = run(copy)
        verdict = 'killed' if code != 0 else 'SURVIVED'
        if code == 0:
            survivors.append(name)
        print(f'{verdict:8s} {name}: {last}')
    print(f'{len(MUTANTS) - len(survivors)} of {len(MUTANTS)} mutants killed')
    sys.exit(1 if survivors else 0)


if __name__ == '__main__':
    main(sys.argv[1])
