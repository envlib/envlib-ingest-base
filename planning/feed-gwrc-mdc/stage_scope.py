"""Build the review scope for round tethys-feed-gwrc-mdc-plan-1, with every secret-shaped value redacted in the copies.

    python stage_scope.py SCOPE_DIR
"""
import pathlib
import re
import shutil
import subprocess
import sys

HOME = pathlib.Path.home()
TR = HOME / 'git/tethys-repos'
ER = HOME / 'git/envlib-repos'
FR = HOME / 'git/forecasts-repos'
HERE = pathlib.Path(__file__).parent
PLAN = HOME / '.claude/plans/ticklish-frolicking-wolf-of-ceba2253-8206-473f-a32c-5da5bc9c7560.md'
SITE = TR / 'tethys-extraction-envlib/.venv/lib/python3.10/site-packages'

SECRET_KEY = re.compile(r'^(\s*-?\s*["\']?[\w.-]*(key|secret|dsn|password|token)[\w.-]*["\']?\s*[:=]\s*)(\S.*)$', re.I)
DSN = re.compile(r'https?://[0-9a-fA-F]{16,}@[^\s\'"]+')
DSN_ASSIGN = re.compile(r'((dsn|sentry_dsn)\s*=\s*)([\'"])[^\'"]+\3', re.I)


def git_files(repo, *paths):
    out = subprocess.run(['git', '-C', str(repo), 'ls-files', '-co', '--exclude-standard', *paths],
                         check=True, capture_output=True, text=True).stdout.split('\n')
    return [p for p in out if p and (repo / p).is_file()]


def redact_text(text):
    lines = []
    for line in text.split('\n'):
        m = SECRET_KEY.match(line)
        if m and not m.group(3).startswith(('<redacted', '#')) and m.group(3).strip() not in ("''", '""', 'null', '{}'):
            line = m.group(1) + '<redacted>'
        line = DSN.sub('<redacted-dsn>', line)
        line = DSN_ASSIGN.sub(lambda mm: f'{mm.group(1)}{mm.group(3)}<redacted-dsn>{mm.group(3)}', line)
        lines.append(line)
    return '\n'.join(lines)


def copy(src, dst, redact=False):
    dst.parent.mkdir(parents=True, exist_ok=True)
    if redact:
        dst.write_text(redact_text(src.read_text()))
    else:
        shutil.copy2(src, dst)


def main():
    scope = pathlib.Path(sys.argv[1])
    if scope.exists():
        shutil.rmtree(scope)
    scope.mkdir(parents=True)
    copy(PLAN, scope / 'PLAN.md')
    feed = TR / 'tethys-extraction-envlib'
    for p in git_files(feed):
        copy(feed / p, scope / 'tethys-extraction-envlib' / p)
    for pkg in ('tethys_utils', 'tethysts', 'tethys_data_models', 's3tethys'):
        for f in (SITE / pkg).rglob('*.py'):
            copy(f, scope / 'tethys-libs-installed' / pkg / f.relative_to(SITE / pkg))
    vers = sorted(d.name for d in SITE.glob('*.dist-info')
                  if re.match(r'(tethys|s3tethys|numpy-|pandas-|xarray-|hdf5tools|h5py|scipy-|zstandard)', d.name))
    (scope / 'tethys-libs-installed/VERSIONS.txt').write_text(
        'dist-info names in tethys-extraction-envlib/.venv (Python 3.10), the environment the GDC rehearsal ran in:\n'
        + '\n'.join(vers) + '\n')
    base = TR / 'tethys-extraction-base'
    for p in ('pip/Dockerfile', 'pip/requirements_base.txt', 'pip/requirements_tethys.txt', 'pyproject.toml', 'uv.lock'):
        copy(base / p, scope / 'tethys-extraction-base' / p)
    for repo in ('tethys-extraction-gwrc', 'tethys-extraction-mdc'):
        for p in git_files(TR / repo, 'env-raw'):
            copy(TR / repo / p, scope / 'old-extractions' / repo / p, redact=True)
    api = ER / 'envlib-api'
    for p in git_files(api, 'envlib_api', 'docker-swarm.yml', 'pyproject.toml'):
        copy(api / p, scope / 'envlib-api' / p)  # a public repo with no secrets: redaction would mangle its code
    copy(ER / 'ingest/envlib-ingest-base/envlib_ingest_base/runner.py', scope / 'envlib-ingest-base/runner.py')
    for c in ('gwrc', 'mdc', 'gdc'):
        r = ER / f'ingest/envlib-ingest-{c}'
        for p in ('config.py', 'docker-swarm.yml'):
            copy(r / p, scope / 'council-repos' / f'envlib-ingest-{c}' / p)
    for f in ('hutt-flow-forecast', 'mdc-flow-forecasts'):
        for p in ('model/run_model.py', 'model/parameters.yml', 'model/docker-swarm.yml'):
            copy(FR / f / p, scope / 'forecasts' / f / p, redact=True)
    for p in ('bucket.py', 'bucket.json', 'stations.py', 'stations.json', 'stations.log', 'writers.py', 'writers.txt',
              'swarm-timings.md', 'README.md'):
        copy(HERE / p, scope / 'data' / p)  # written this session; swept with the rest
    print(f'staged {sum(1 for _ in scope.rglob("*") if _.is_file())} files in {scope}')


if __name__ == '__main__':
    main()
