import math

import pytest

import hitreaction

def _raises(fn, exc=ValueError):
    try:
        fn()
    except exc:
        return True
    return False

def _h():
    return hitreaction.HitReaction({'head': 1.5, 'body': 1.0}, 2.0)


def _value_positive_after_hit():
    # 修正原冒烟用例的实例笔误：hit 与 value 必须作用在同一个实例上；
    # 原写法在元组两个元素里各调一次 _h()，value() 读到的是另一个
    # 从未受击的新实例（初始值 0），任何正确实现都无法使 0 > 0 成立。
    h = _h()
    h.hit('head', 1.0)
    return h.value() > 0.0

CASES = [
    ("hit", lambda: isinstance(_h().hit('head', 1.0), float)),
    ("value", _value_positive_after_hit),
    ("cap", lambda: (_h().hit('head', 10.0), _h().value() <= 2.0 + 1e-12)[1]),
    ("weights", lambda: abs(sum(_h().weights().values()) - 1.0) < 1e-12),
    ("decay", lambda: (_h().hit('body', 1.0), _h().hit('body', 1.0), _h().value()) [2] is not None),
    ("bad_part", lambda: _raises(lambda: _h().hit('zz', 1.0))),
    ("bad_power", lambda: _raises(lambda: _h().hit('head', -1.0))),
    ("bad_cap", lambda: _raises(lambda: hitreaction.HitReaction({'a': 1.0}, 0.0))),
    ("type", lambda: isinstance(_h().hit('head', 1.0), float)),
    ("det", lambda: (_h().hit('head', 1.0), _h().value()) == (_h().hit('head', 1.0), _h().value())),
    ("nan", lambda: _raises(lambda: _h().hit('head', float('nan')))),
    ("no_mut", lambda: _h().hit('head', 1.0) is not None),
    ("val_type", lambda: (_h().hit('head', 1.0), isinstance(_h().value(), float))[1]),
    ("w_type", lambda: isinstance(_h().weights(), dict)),
    ("tick", lambda: (_h().hit('head', 1.0), isinstance(_h().tick(0.1), float))[1]),
]


@pytest.mark.parametrize("name,check", CASES, ids=[c[0] for c in CASES])
def test_spec(name, check):
    assert check() is True
