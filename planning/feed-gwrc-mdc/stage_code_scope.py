"""Build the scope for round tethys-feed-gwrc-mdc-code-1 (code review of the MDC+GWRC feed).

    python stage_code_scope.py SCOPE_DIR
"""
import pathlib
import re
import shutil
import subprocess
import sys

HOME = pathlib.Path.home()
TR = HOME / 'git/tethys-repos'
ER = HOME / 'git/envlib-repos'
PLAN = HOME / '.claude/plans/ticklish-frolicking-wolf-of-ceba2253-8206-473f-a32c-5da5bc9c7560.md'
FEED = TR / 'tethys-extraction-envlib'
SITE = FEED / '.venv/lib/python3.10/site-packages'
LOGS = HOME / 'data/tethys-feed-rehearsal/logs'
EVID = ER / 'ingest/envlib-ingest-base/planning/feed-gwrc-mdc'


def git_files(repo, *paths):
    out = subprocess.run(['git', '-C', str(repo), 'ls-files', '-co', '--exclude-standard', *paths],
                         check=True, capture_output=True, text=True).stdout.split('\n')
    return [p for p in out if p and (repo / p).is_file()]


def copy(src, dst):
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)


def newest(pattern):
    return sorted(LOGS.glob(pattern), key=lambda p: p.stat().st_mtime)[-1]


def main():
    scope = pathlib.Path(sys.argv[1])
    if scope.exists():
        shutil.rmtree(scope)
    scope.mkdir(parents=True)
    copy(PLAN, scope / 'PLAN.md')
    for p in git_files(FEED):
        copy(FEED / p, scope / 'tethys-extraction-envlib' / p)
    # the committed versions, so the change can be diffed
    for p in ('feed.py', 'transfers.yml', 'docker-swarm.yml', 'README.md', 'checks/compare.py', 'checks/rehearse.py'):
        text = subprocess.run(['git', '-C', str(FEED), 'show', f'HEAD:{p}'], check=True, capture_output=True,
                              text=True).stdout
        dst = scope / 'tethys-extraction-envlib-HEAD' / p
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(text)
    for pkg in ('tethys_utils', 'tethysts', 'tethys_data_models', 's3tethys'):
        for f in (SITE / pkg).rglob('*.py'):
            copy(f, scope / 'tethys-libs-installed' / pkg / f.relative_to(SITE / pkg))
    vers = sorted(d.name for d in SITE.glob('*.dist-info')
                  if re.match(r'(tethys|s3tethys|numpy-|pandas-|xarray-|sentry|moto|boto3|requests-)', d.name))
    (scope / 'tethys-libs-installed/VERSIONS.txt').write_text(
        'dist-info names in tethys-extraction-envlib/.venv (Python 3.10), the environment the rehearsals ran in:\n'
        + '\n'.join(vers) + '\n')
    sentry = SITE / 'sentry_sdk/integrations/excepthook.py'
    copy(sentry, scope / 'tethys-libs-installed/sentry_sdk/integrations/excepthook.py')
    base = TR / 'tethys-extraction-base'
    for p in ('pip/Dockerfile', 'pip/requirements_base.txt', 'pip/requirements_tethys.txt', 'pyproject.toml'):
        copy(base / p, scope / 'tethys-extraction-base' / p)
    api = ER / 'envlib-api'
    for p in git_files(api, 'envlib_api'):
        if '/tests/' not in p:
            copy(api / p, scope / 'envlib-api' / p)
    copy(ER / 'ingest/envlib-ingest-base/envlib_ingest_base/runner.py', scope / 'envlib-ingest-base/runner.py')
    for name, src in (('rehearse-gwrc-env.log', newest('gwrc-env-full-*.log')),
                      ('rehearse-gdc.log', newest('gdc-full-*.log')),
                      ('feed-mutants.log', newest('feed-mutants-*.log'))):
        copy(src, scope / 'data' / name)
    for p in ('bucket.json', 'stations-fixed.json', 'stations-fixed.log', 'swarm-timings.md'):
        copy(EVID / p, scope / 'data' / p)
    print(f'staged {sum(1 for _ in scope.rglob("*") if _.is_file())} files in {scope}')


if __name__ == '__main__':
    main()
