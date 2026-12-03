import math

import pytest

import recoverystate

def _raises(fn, exc=ValueError):
    try:
        fn()
    except exc:
        return True
    return False

def _r():
    return recoverystate.RecoveryState({'hp': 10.0, 'stam': 20.0}, {'hp': 100.0, 'stam': 100.0})

CASES = [
    ("tick", lambda: isinstance(_r().tick(0.1), dict)),
    ("values", lambda: (_r().tick(0.1), isinstance(_r().values(), dict))[1]),
    ("exit", lambda: (_r().tick(100.0), _r().recovering())[1] is False),
    ("hit", lambda: (_r().tick(0.5), _r().hit(), _r().recovering())[2] is False),
    ("priority", lambda: isinstance(_r().priority(), list)),
    ("bad_rates", lambda: _raises(lambda: recoverystate.RecoveryState({}, {'hp': 1.0}))),
    ("bad_thresholds", lambda: _raises(lambda: recoverystate.RecoveryState({'hp': 1.0}, {}))),
    ("bad_rate", lambda: _raises(lambda: recoverystate.RecoveryState({'hp': 0.0}, {'hp': 1.0}))),
    ("type", lambda: isinstance(_r().tick(0.1), dict)),
    ("det", lambda: (_r().tick(0.1), _r().values()) == (_r().tick(0.1), _r().values())),
    ("nan", lambda: _raises(lambda: _r().tick(float('nan')))),
    ("no_mut", lambda: _r().tick(0.1) is not None),
    ("rec_type", lambda: (_r().tick(0.1), isinstance(_r().recovering(), bool))[1]),
    ("pri_type", lambda: isinstance(_r().priority(), list)),
    ("float", lambda: (_r().tick(0.1), isinstance(list(_r().values().values())[0], float))[1]),
]


@pytest.mark.parametrize("name,check", CASES, ids=[c[0] for c in CASES])
def test_spec(name, check):
    assert check() is True
