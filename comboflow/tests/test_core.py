import math

import pytest

import comboflow

def _raises(fn, exc=ValueError):
    try:
        fn()
    except exc:
        return True
    return False

def _c():
    return comboflow.ComboFlow(0.1)

CASES = [
    ("node", lambda: isinstance(_c().node('a', True), bool)),
    ("feed", lambda: (_c().node('a', True), isinstance(_c().feed('a', 0.0), str))[1]),
    ("edge", lambda: (_c().node('a', True), isinstance(_c().edge('a', 'b', 1.0), bool))[1]),
    ("weights", lambda: (_c().node('a', True), _c().edge('a', 'b', 0.5), abs(sum(_c().weights('a')) - 1.0))[2] < 1e-12),
    ("fallback", lambda: (_c().node('a', True), _c().feed('a', 99.0), isinstance(_c().current(), str))[2]),
    ("bad_tol", lambda: _raises(lambda: comboflow.ComboFlow(0.0))),
    ("bad_node", lambda: _raises(lambda: _c().node('', True))),
    ("bad_feed", lambda: _raises(lambda: _c().feed('zz', 0.0))),
    ("type", lambda: isinstance(_c().node('a', True), bool)),
    ("det", lambda: (_c().node('a', True), _c().current()) == (_c().node('a', True), _c().current())),
    ("nan", lambda: _raises(lambda: _c().feed('a', float('nan')))),
    ("no_mut", lambda: _c().node('a', True) is not None),
    ("cur_type", lambda: (_c().node('a', True), isinstance(_c().current(), str))[1]),
    ("w_type", lambda: (_c().node('a', True), isinstance(_c().weights('a'), list))[1]),
    ("float_free", lambda: isinstance(_c().tolerance(), float)),
]


@pytest.mark.parametrize("name,check", CASES, ids=[c[0] for c in CASES])
def test_spec(name, check):
    assert check() is True
