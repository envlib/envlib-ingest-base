"""Mutation check of envlib-nz-exit's prepare_wg_conf.py and its tests (review nz-exit-code-1, finding C): each mutant
undoes one protection in a scratch copy, and the tests must fail against it.

    uv run --no-project --with pytest python planning/nz-exit/wg_conf_mutants.py

Exit 1 if any mutant survives. The repo is never modified.
"""

import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

REPO = pathlib.Path('~/git/envlib-repos/envlib-nz-exit').expanduser()
MUTANTS = {  # name: [(old, new), ...], each old once in prepare_wg_conf.py
    'a malformed line echoed': [("fail(f'line {n} is not \"Name = value\" inside a section')",
                                 "fail(f'line {n} is not \"Name = value\" inside a section: {raw!r}')")],
    'an unknown field skipped': [("            fail(f'line {n}: an unknown field in [{section.capitalize()}]')",
                                  '            continue')],
    'names case-sensitive': [('{n.lower(): n for n in ns}', '{n: n for n in ns}'),
                             ('.get(key.strip().lower())', '.get(key.strip())')],
    'a repeat keeps the last': [("f'{conf[section][name]}, {value}' if name in conf[section] else value", 'value')],
    'a repeated single field accepted': [('        if name in conf[section] and name not in MULTI:', '        if False:')],
    'the key check removed': [('    if not ok:\n        fail', '    if False:\n        fail')],
    'IPv6 endpoint accepted': [("    if host.startswith('[') or ':' in host:", '    if False:')],
    'source equal to target accepted': [('    if src.resolve() == dst.resolve():', '    if False:')],
    'AllowedIPs written': [("'peer': ('PublicKey', 'PresharedKey', 'Endpoint')}",
                            "'peer': ('PublicKey', 'PresharedKey', 'AllowedIPs', 'Endpoint')}")],
    'written in place (mode widened, symlink followed)': [
        ("    fd, tmp = tempfile.mkstemp(dir=dst.parent, prefix='.wg-', suffix='.tmp')  # created 0600",
         "    fd, tmp = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), str(dst)")],
    'the config printed': [("    write_private(dst, '\\n'.join(out))", "    write_private(dst, '\\n'.join(out))\n    print(out)")],
}  # fmt: skip


def run(root):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
    r = subprocess.run([sys.executable, '-m', 'pytest', '-q', '-x', '-p', 'no:cacheprovider', 'tests'], cwd=root,
                       env=env, capture_output=True, text=True, timeout=120)  # fmt: skip
    lines = r.stdout.strip().splitlines()
    failed = [ln.split('::')[-1].split(' - ')[0] for ln in lines if ln.startswith('FAILED')]
    return r.returncode, (lines[-1] if lines else r.stderr[-200:]) + (f' (by {failed[0]})' if failed else '')


def copy(d):
    root = pathlib.Path(d) / 'exit'
    root.mkdir()
    shutil.copy2(REPO / 'prepare_wg_conf.py', root)
    shutil.copytree(REPO / 'tests', root / 'tests', ignore=shutil.ignore_patterns('__pycache__'))
    return root


def main():
    with tempfile.TemporaryDirectory() as d:
        code, last = run(copy(d))
    print(f'baseline (copy): exit {code}: {last}')
    if code != 0:
        sys.exit('the baseline must pass')
    survivors = []
    for name, edits in MUTANTS.items():
        with tempfile.TemporaryDirectory() as d:
            root = copy(d)
            f = root / 'prepare_wg_conf.py'
            text = f.read_text()
            for old, new in edits:
                if text.count(old) != 1:
                    sys.exit(f'mutant {name!r}: its text occurs {text.count(old)} times')
                text = text.replace(old, new)
            f.write_text(text)
            code, last = run(root)
        if code == 0:
            survivors.append(name)
        print(f'{"killed" if code else "SURVIVED":8s} {name}: {last}')
    print(f'{len(MUTANTS) - len(survivors)} of {len(MUTANTS)} mutants killed')
    sys.exit(1 if survivors else 0)


if __name__ == '__main__':
    main()
