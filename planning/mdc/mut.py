"""Mutation runner: apply one defect to a COPY of the toolkit package, run the given tests against the copy.

usage: python mut.py MUTANTS.py TEST [TEST ...]
MUTANTS.py defines MUTANTS = [(name, relative_file, old, new), ...]; each old must occur exactly once.
A mutant is KILLED when the tests fail. Prints one line per mutant and exits 1 if any survives.
"""
import os
import pathlib
import runpy
import shutil
import subprocess
import sys
import tempfile

REPO = pathlib.Path('~/git/envlib-repos/ingest/envlib-ingest-base').expanduser()
PKG = REPO / 'envlib_ingest_base'


def run(root, tests):
    env = dict(os.environ, PYTHONPATH=str(root), PYTHONDONTWRITEBYTECODE='1')
    probe = subprocess.run(['uv', 'run', '--project', str(REPO), 'python', '-c',
                            'import envlib_ingest_base as m; print(m.__file__)'],
                           env=env, capture_output=True, text=True, cwd=root, check=True)
    assert probe.stdout.strip().startswith(str(root)), probe.stdout
    tpaths = [str(root / 'envlib_ingest_base' / 'tests' / t) for t in tests]
    r = subprocess.run(['uv', 'run', '--project', str(REPO), 'pytest', '-q', '-x', '-p', 'no:cacheprovider', *tpaths],
                       env=env, capture_output=True, text=True, cwd=root, timeout=600)
    return r.returncode, r.stdout.strip().splitlines()[-1] if r.stdout.strip() else r.stderr[-300:]


def main():
    mutants = runpy.run_path(sys.argv[1])['MUTANTS']
    tests = sys.argv[2:]
    survived = 0
    with tempfile.TemporaryDirectory() as td:
        root = pathlib.Path(td)
        shutil.copytree(PKG, root / 'envlib_ingest_base', ignore=shutil.ignore_patterns('__pycache__'))
        code, last = run(root, tests)
        print(f'BASELINE  rc={code}  {last}')
        assert code == 0, 'the unmutated copy must pass'
        for name, rel, old, new in mutants:
            f = root / 'envlib_ingest_base' / rel
            src = (PKG / rel).read_text()
            n = src.count(old)
            if n != 1:
                print(f'BAD       {name}: pattern found {n} times')
                survived += 1
                continue
            f.write_text(src.replace(old, new))
            try:
                code, last = run(root, tests)
            finally:
                f.write_text(src)
            killed = code != 0
            survived += not killed
            print(f'{"KILLED " if killed else "SURVIVED"}  {name}: {last}')
    sys.exit(1 if survived else 0)


if __name__ == '__main__':
    main()
