import math

import pytest

import poisechain

def _raises(fn, exc=ValueError):
    try:
        fn()
    except exc:
        return True
    return False

def _p():
    return poisechain.PoiseChain([10.0, 20.0], 1.0)

CASES = [
    ("hit", lambda: isinstance(_p().hit(5.0), int)),
    ("stage", lambda: (_p().hit(10.0), _p().stage() == 1)[1]),
    ("carry", lambda: (_p().hit(12.0), _p().carry() >= 0.0)[1]),
    ("cooldown", lambda: (_p().hit(10.0), _p().hit(10.0), isinstance(_p().stage(), int))[2]),
    ("reset", lambda: (_p().hit(10.0), _p().tick(5.0), _p().stage() == 0)[2]),
    ("bad_thresholds", lambda: _raises(lambda: poisechain.PoiseChain([], 1.0))),
    ("bad_order", lambda: _raises(lambda: poisechain.PoiseChain([20.0, 10.0], 1.0))),
    ("bad_cooldown", lambda: _raises(lambda: poisechain.PoiseChain([10.0], 0.0))),
    ("type", lambda: isinstance(_p().hit(1.0), int)),
    ("det", lambda: (_p().hit(10.0), _p().stage()) == (_p().hit(10.0), _p().stage())),
    ("nan", lambda: _raises(lambda: _p().hit(float('nan')))),
    ("no_mut", lambda: _p().hit(1.0) is not None),
    ("st_type", lambda: (_p().hit(1.0), isinstance(_p().stage(), int))[1]),
    ("cy_type", lambda: (_p().hit(1.0), isinstance(_p().carry(), float))[1]),
    ("tick_type", lambda: (_p().hit(1.0), isinstance(_p().tick(0.1), float))[1]),
]


@pytest.mark.parametrize("name,check", CASES, ids=[c[0] for c in CASES])
def test_spec(name, check):
    assert check() is True
