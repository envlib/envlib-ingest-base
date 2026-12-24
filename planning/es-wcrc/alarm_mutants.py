"""Mutation check of the 0.18.0 alarm rule (an event series' fit is alarmed on the daily run only, every other hourly).
Each mutant runs in its own scratch copy, all at once. Run from the toolkit: ``uv run python planning/es-wcrc/alarm_mutants.py``.
Exit 1 if a mutant survives or the unchanged copy fails. The repo itself is never modified."""

import concurrent.futures
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parents[2]
RULE = "    alarms = deep or _event_gap(config, cfg['series']) is None\n"
MUTANTS = {
    '(unchanged)': (RULE, RULE),
    'alarmed on every run (before 0.18.0)': (RULE, '    alarms = True\n'),
    'every alarm on the daily run only': (RULE, '    alarms = deep\n'),
    'event series never alarmed': (RULE, "    alarms = _event_gap(config, cfg['series']) is None\n"),
    'the rule inverted': (RULE, "    alarms = deep or _event_gap(config, cfg['series']) is not None\n"),
    'the flag not passed on': ('now, pub_start, alarms=alarms)', 'now, pub_start)'),
    'deep passed as False': ('raw_start, pub_start, deep)  # fmt', 'raw_start, pub_start, False)  # fmt'),
}


def run(item):
    name, (old, new) = item
    with tempfile.TemporaryDirectory() as d:
        shutil.copytree(REPO / 'envlib_ingest_base', pathlib.Path(d) / 'envlib_ingest_base',
                        ignore=shutil.ignore_patterns('__pycache__'))  # fmt: skip
        p = pathlib.Path(d) / 'envlib_ingest_base' / 'runner.py'
        s = p.read_text()
        assert s.count(old) == 1, (name, s.count(old))
        p.write_text(s.replace(old, new))
        code = ('import sys, pytest, envlib_ingest_base as e; assert e.__file__.startswith(sys.argv[1]), e.__file__; '
                'sys.exit(pytest.main(["-q", "-p", "no:cacheprovider", "-k", "alarm", '
                '"envlib_ingest_base/tests/test_event_totals.py", "envlib_ingest_base/tests/test_runner.py"]))')
        r = subprocess.run([sys.executable, '-c', code, d], cwd=d, capture_output=True, text=True, timeout=60,
                           env={**os.environ, 'PYTHONPATH': d, 'PYTHONDONTWRITEBYTECODE': '1'}, check=False)  # fmt: skip
        failed = [ln.split('::')[1].split(' ')[0] for ln in r.stdout.splitlines() if ln.startswith('FAILED')]
        return name, r.returncode, failed, r.stdout[-300:] + r.stderr[-300:]


bad = 0
with concurrent.futures.ThreadPoolExecutor(4) as ex:
    for name, rc, failed, tail in ex.map(run, MUTANTS.items()):
        ok = rc == 0 if name == '(unchanged)' else (rc == 1 and bool(failed))
        bad += not ok
        print('ok  ' if ok else 'BAD ', name, '->', failed or f'exit {rc}', '' if ok else tail)
sys.exit(bool(bad))
