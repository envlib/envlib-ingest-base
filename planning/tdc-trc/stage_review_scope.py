"""Build the scope for round tdc-trc-gate-code-1 (code review of the gate change of 2026-12-11, and TDC's tethys rain).

    python stage_review_scope.py SCOPE_DIR

The tethys extractions' parameters.yml hold plaintext keys: they are copied through the plan round's redaction
(planning/feed-gwrc-mdc/stage_scope.py), and the scope is then swept with planning/feed-gwrc-mdc/sweep.py --plant and
value_sweep.py.
"""

import pathlib
import re
import shutil
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'feed-gwrc-mdc'))
from stage_scope import redact_text  # noqa: E402

HOME = pathlib.Path.home()
TR = HOME / 'git/tethys-repos'
ING = HOME / 'git/envlib-repos/ingest'
FEED = TR / 'tethys-extraction-envlib'
SITE = FEED / '.venv/lib/python3.10/site-packages'
BASE = ING / 'envlib-ingest-base'
CHANGED = ('checks/gate.py', 'checks/local_dump.py', 'checks/gate_plants.py', 'checks/gate_mutants.py', 'README.md')


def git_files(repo, *paths):
    out = subprocess.run(['git', '-C', str(repo), 'ls-files', '-co', '--exclude-standard', *paths],
                         check=True, capture_output=True, text=True).stdout.split('\n')
    return [p for p in out if p and (repo / p).is_file()]


PRIVATE = re.compile(r'^(\s*(?:sender_address|receiver_address|smtp_server|sender_password)\s*:\s*).*$', re.M)


def copy(src, dst, redact=False):
    dst.parent.mkdir(parents=True, exist_ok=True)
    if redact:  # the keys and DSNs, and the alert email's addresses and server (private, not secret)
        dst.write_text(PRIVATE.sub(r'\1<redacted>', redact_text(src.read_text())))
    else:
        shutil.copy2(src, dst)


def main():
    scope = pathlib.Path(sys.argv[1])
    if scope.exists():
        shutil.rmtree(scope)
    scope.mkdir(parents=True)
    for p in git_files(FEED):
        copy(FEED / p, scope / 'tethys-extraction-envlib' / p)
    for p in CHANGED:  # the committed versions, so the change can be diffed
        text = subprocess.run(['git', '-C', str(FEED), 'show', f'HEAD:{p}'], check=True, capture_output=True,
                              text=True).stdout
        dst = scope / 'tethys-extraction-envlib-HEAD' / p
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(text)
    for f in (SITE / 'tethys_utils').rglob('*.py'):
        if 'tests' not in f.relative_to(SITE / 'tethys_utils').parts:  # its tests hold an email address
            copy(f, scope / 'tethys-libs-installed/tethys_utils' / f.relative_to(SITE / 'tethys_utils'))
    for p in ('resample.py', 'runner.py', 'hilltop.py', 'hilltop_council.py', 'hilltop_assess.py', 'intervals.py'):
        copy(BASE / 'envlib_ingest_base' / p, scope / 'envlib-ingest-base/envlib_ingest_base' / p)
    copy(BASE / 'README.md', scope / 'envlib-ingest-base/README.md')
    for p in git_files(BASE, 'planning/tdc-trc'):
        copy(BASE / p, scope / 'envlib-ingest-base' / p)
    for council in ('tdc', 'trc'):
        repo = ING / f'envlib-ingest-{council}'
        for p in git_files(repo):
            copy(repo / p, scope / f'envlib-ingest-{council}' / p)
    for repo in ('tethys-extraction-tasman-dc', 'tethys-extraction-trc'):
        for p in ('env-raw/env_data.py', 'env-raw/Dockerfile', 'env-raw/requirements.txt', 'env-raw/docker-swarm.yml'):
            if (TR / repo / p).exists():
                copy(TR / repo / p, scope / 'old-extractions' / repo / p, redact=True)
        copy(TR / repo / 'env-raw/parameters.yml', scope / 'old-extractions' / repo / 'env-raw/parameters.yml',
             redact=True)
    for council in ('tdc', 'trc'):
        gate = HOME / f'data/{council}-gate-2026-12-11'
        for sub in ('dump', 'tethys', 'logs'):
            for f in (gate / sub).rglob('*'):
                if f.is_file():
                    copy(f, scope / 'data' / council / sub / f.relative_to(gate / sub))
        for f in gate.glob('*.json'):
            copy(f, scope / 'data' / council / f.name)
    print(f'staged {sum(1 for _ in scope.rglob("*") if _.is_file())} files in {scope}')


if __name__ == '__main__':
    main()
