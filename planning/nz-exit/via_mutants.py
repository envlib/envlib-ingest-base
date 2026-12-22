"""Mutation check of the route's tests (``ENVLIB_HILLTOP_VIA``, plan nz-exit step 1): each mutant undoes one guarded
behaviour in a scratch copy of the toolkit, and the tests must fail against it. Run from the toolkit:

    uv run python planning/nz-exit/via_mutants.py

Exit 1 if any mutant survives. The repo itself is never modified; the copy is checked to be the code under test.
(The runner is planning/boprc-orc/sos_mutants.py's, with this plan's mutants.)
"""

import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parents[2]
TESTS = ['envlib_ingest_base/tests/test_hilltop_via.py']
H = 'envlib_ingest_base/hilltop.py'
S = 'envlib_ingest_base/hilltop_survey.py'
MUTANTS = {
    'the variable not read': (H, '        self.via = hilltop_via()  #', '        self.via = None  #'),
    "only 'http' routed": (H, "{'http': self.via, 'https': self.via}", "{'http': self.via}"),
    'the survey path given fresh arguments': (S, '    kw = dict(src.requests_kwargs)', '    kw = {}'),
    "the constructor's SiteList direct": (H, 'self.ht = self._call(Hilltop, base_url, hts, timeout=timeout, **requests_kwargs)',
                                          'self.ht = self._call(Hilltop, base_url, hts, timeout=timeout)'),
    'whitespace accepted': (H, '    if not raw or any(c.isspace() for c in raw):', '    if not raw:'),
    'an empty value accepted as direct': (H, '    if not raw or any(c.isspace() for c in raw):',
                                          '    if not raw:\n        return None, None\n    if any(c.isspace() for c in raw):'),
    'a missing port accepted': (H, 'or not u.hostname or not port:', 'or not u.hostname:'),
    'port 0 accepted': (H, 'or not u.hostname or not port:', 'or not u.hostname or port is None:'),
    'a missing host accepted': (H, "not in ('http', 'https') or not u.hostname or", "not in ('http', 'https') or"),
    'an IPv6 address accepted': (H, "    if '[' in u.netloc or ':' in u.hostname:", '    if False:'),
    'credentials accepted': (H, '    if u.username is not None or u.password is not None or u.path', '    if u.path'),
    'a user name alone accepted': (H, '    if u.username is not None or u.password', '    if u.password'),
    'a path accepted': (H, "or u.path not in ('', '/') or u.query", 'or u.query'),
    'a fragment accepted': (H, ' or u.query or u.fragment:', ' or u.query:'),
    # review nz-exit-code-1, finding B: the raising frame must not hold the value (Sentry sends its locals)
    'the raising frame holds the value': (
        H, '    via, problem = _via_checked((os.environ if environ is None else environ)[VIA_ENV])',
        '    raw = (os.environ if environ is None else environ)[VIA_ENV]\n    via, problem = _via_checked(raw)'),
    "the value not normalised": (H, "    return f'{u.scheme}://{u.hostname}:{port}', None", '    return raw, None'),
    'the refusal beside proxies= removed': (H, "            if 'proxies' in requests_kwargs:", '            if False:'),
    'the log line removed': (H, "            logger.info('Hilltop requests go through %s (%s)', self.via, VIA_ENV)\n", ''),
    'ViaUnreachable never raised': (H, '            if self.via is None:\n                raise\n', '            raise\n'),
    'ViaUnreachable raised without a route': (H, '            if self.via is None:\n                raise\n', ''),
    'the cause not chained': (H, '            raise ViaUnreachable(msg) from e', '            raise ViaUnreachable(msg) from None'),
    # review nz-exit-code-1, finding A: which side answered
    'the exit test ignored': (H, '            why = _exit_answers(u.hostname, u.port)', '            why = None'),
    'the exit test inverted': (H, '    except OSError as e:\n        return f', '    except OSError:\n        return None\n        return f'),
    # review nz-exit-code-1, finding D: every wrapped call, and the wrapped set
    'GetData not wrapped': (H, '            df = self._call(self.ht.get_data, site_name,', '            df = (self.ht.get_data)(site_name,'),
    'site_rows not wrapped': (H, '        df = self._call(self.ht.get_site_list, location=', '        df = (self.ht.get_site_list)(location='),
    'measurement_list not wrapped': (H, '        ml = self._call(self.ht.get_measurement_list, site_name)',
                                     '        ml = self.ht.get_measurement_list(site_name)'),
    "the survey's SiteList not wrapped": (S, '    sl = src._call(src.ht.get_site_list, location=', '    sl = (src.ht.get_site_list)(location='),
    "the survey's MeasurementList not wrapped": (S, '    ml = src._call(web_service.measurement_list, src.base_url,',
                                                 '    ml = (web_service.measurement_list)(src.base_url,'),
    'every exception wrapped (an empty window too)': (H, '        except requests.exceptions.RequestException as e:\n            if self.via',
                                                      '        except Exception as e:\n            if self.via'),
    'the SOS warning removed': ('envlib_ingest_base/hilltop_council.py',
                                '        if os.environ.get(hilltop.VIA_ENV) is not None:', '        if False:'),
    "conftest's variable misspelt": ('envlib_ingest_base/tests/conftest.py', "VIA_ENV = 'ENVLIB_HILLTOP_VIA'",
                                     "VIA_ENV = 'ENVLIB_HILLTOP_PROXY'"),
}  # fmt: skip


def run(root):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', PYTHONPATH=str(root))
    env.pop('ENVLIB_HILLTOP_VIA', None)
    r = subprocess.run([sys.executable, '-m', 'pytest', '-q', '-x', '-p', 'no:cacheprovider', *TESTS], cwd=root,
                       env=env, capture_output=True, text=True, timeout=120)  # fmt: skip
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
