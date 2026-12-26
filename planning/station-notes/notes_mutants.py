"""Mutants of the 0.19.0 change and of clear_notes.py, each on its own copy of the repo; every one must fail its tests.

    uv run python planning/station-notes/notes_mutants.py"""
import concurrent.futures as cf, os, pathlib, shutil, subprocess, sys, tempfile
ROOT = pathlib.Path(__file__).resolve().parents[2]
S, H, A, C = 'envlib_ingest_base/stations.py', 'envlib_ingest_base/hilltop.py', 'envlib_ingest_base/hilltop_assess.py', 'planning/station-notes/clear_notes.py'
T, TH, TA, TC = 'envlib_ingest_base/tests/test_station_texts.py', 'envlib_ingest_base/tests/test_hilltop.py', 'envlib_ingest_base/tests/test_hilltop_assess.py', 'planning/station-notes/test_clear_notes.py'
M = [
    ('field back in the builders', S, "    'lawa_id': STATION_LAWA_ID_VAR,\n}", "    'lawa_id': STATION_LAWA_ID_VAR,\n    'comment': 'station_comment',\n}", T),
    ('Comment requested again', H, "'Altitude', 'DataLicense'", "'Altitude', 'Comment', 'DataLicense'", TH),
    ('comment back in the stations dict', H, "            'lawa_id': r.get('LawaSiteID'),\n", "            'lawa_id': r.get('LawaSiteID'),\n            'comment': r.get('Comment'),\n", TH),
    ('comment back in the assessment', A, "                    'important': sid", "                    'comment': 'The data belongs to', 'important': sid", TA),
    ('no overwrite before the delete', C, '        if n:\n', '        if False:\n', TC),
    ('overwrite not pushed', C, '            res = ds.push()\n            if not res.updated or res.failures:\n', '            if False:\n                res = None\n', TC),
    ('variable not deleted', C, '        del ds[VAR]\n', '        pass\n', TC),
    ('nothing published', C, '    publish()\n    return', '    return', TC),
    ('fingerprint blind to values', C, 'hashlib.sha256(raw).hexdigest()', "''", TC),
    ('fingerprint blind to attributes', C, "{'attrs': {k: v for k, v in dict(ds.attrs).items()}}", '{}', TC),
    ('window inverted', C, 'minute >= WINDOW[0] or minute < WINDOW[1]', 'WINDOW[1] <= minute < WINDOW[0]', TC),
]
def run(m):
    name, f, a, b, t = m
    with tempfile.TemporaryDirectory() as d:
        r = pathlib.Path(d) / 'repo'
        shutil.copytree(ROOT / 'envlib_ingest_base', r / 'envlib_ingest_base', ignore=shutil.ignore_patterns('__pycache__')); shutil.copytree(ROOT / 'planning/station-notes', r / 'planning/station-notes', ignore=shutil.ignore_patterns('__pycache__')); shutil.copy(ROOT / 'pyproject.toml', r)
        if a is not None:
            p = r / f; s = p.read_text(); assert s.count(a) == 1, (name, s.count(a)); p.write_text(s.replace(a, b))
        q = subprocess.run([sys.executable, '-m', 'pytest', '-q', '-x', '-p', 'no:cacheprovider', *t.split()], cwd=r, env=os.environ | {'PYTHONPATH': str(r), 'PYTHONDONTWRITEBYTECODE': '1'}, capture_output=True, text=True, timeout=120)
        return name, q.returncode, q.stdout.strip().splitlines()[-1]
with cf.ThreadPoolExecutor(4) as ex:
    base = run(('no change', S, None, None, ' '.join((T, TH, TA, TC)))); print(base); assert base[1] == 0
    R = list(ex.map(run, M))
for r in R: print('killed  ' if r[1] == 1 else 'SURVIVED', *r)
print(sum(r[1] == 1 for r in R), 'of', len(R), 'killed'); sys.exit(any(r[1] != 1 for r in R))
