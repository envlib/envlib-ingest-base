"""Suite-wide fixtures."""

import pytest

# hilltop.VIA_ENV, written out: importing hilltop here would make every test file need hilltop-py to collect (review
# nz-exit-code-1, finding J); test_hilltop_via.py checks the two agree
VIA_ENV = 'ENVLIB_HILLTOP_VIA'


@pytest.fixture(autouse=True)
def _no_hilltop_route(monkeypatch):
    """A route set in the shell (``ENVLIB_HILLTOP_VIA``) would send every Hilltop test through it, and a bad one fails
    most of the suite (review nz-exit-plan-1, finding J): each test starts without it, and the tests of the route set
    it themselves."""
    monkeypatch.delenv(VIA_ENV, raising=False)
