import math

import pytest

import posturebreak

def _raises(fn, exc=ValueError):
    try:
        fn()
    except exc:
        return True
    return False

def _p():
    return posturebreak.PostureBreak(100.0, 10.0, 2.0)

CASES = [
    ("hit", lambda: isinstance(_p().hit(1.0, 10.0), float)),
    ("ratio", lambda: (_p().hit(1.0, 10.0), _p().ratio() < 1.0)[1]),
    ("break", lambda: (_p().hit(1.0, 1000.0), _p().broken())[1] is True),
    ("no_recover", lambda: (_p().hit(1.0, 1000.0), _p().tick(10.0), _p().ratio() <= 0.0 + 1e-9)[2]),
    ("window", lambda: (_p().hit(1.0, 1000.0), isinstance(_p().window(), tuple))[1]),
    ("bad_max", lambda: _raises(lambda: posturebreak.PostureBreak(0.0, 10.0, 2.0))),
    ("bad_cos", lambda: _raises(lambda: _p().hit(2.0, 1.0))),
    ("bad_dmg", lambda: _raises(lambda: _p().hit(1.0, -1.0))),
    ("type", lambda: isinstance(_p().hit(1.0, 1.0), float)),
    ("det", lambda: (_p().hit(1.0, 1.0), _p().ratio()) == (_p().hit(1.0, 1.0), _p().ratio())),
    ("nan", lambda: _raises(lambda: _p().hit(float('nan'), 1.0))),
    ("no_mut", lambda: _p().hit(1.0, 1.0) is not None),
    ("brk_type", lambda: (_p().hit(1.0, 1.0), isinstance(_p().broken(), bool))[1]),
    ("win_type", lambda: (_p().hit(1.0, 1.0), isinstance(_p().window(), tuple))[1]),
    ("tick_type", lambda: (_p().hit(1.0, 1.0), isinstance(_p().tick(0.1), float))[1]),
]


@pytest.mark.parametrize("name,check", CASES, ids=[c[0] for c in CASES])
def test_spec(name, check):
    assert check() is True
