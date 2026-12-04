"""recoverystate 题面约束的 pytest 规格（与 tests/test_core.py 的冒烟用例互补）。

每个用例前通过 ``RecoveryState.reset()`` 清空类级共享状态，保证用例隔离。
仅依赖标准库与 pytest。
"""

import math
import time

import pytest

import recoverystate
from recoverystate import (
    RecoveryState,
    RecoveryStateError,
    RateError,
    ThresholdError,
    CooldownError,
)

EPS = 1e-12


@pytest.fixture(autouse=True)
def _reset_shared():
    RecoveryState.reset()
    yield
    RecoveryState.reset()


def _three(rates=None, thresholds=None, **over):
    # 不传 rates/thresholds 时使用三条资源的默认配置；传入则整体替换。
    default_rates = {"hp": 10.0, "stam": 20.0, "poise": 5.0}
    default_thresholds = {"hp": 100.0, "stam": 100.0, "poise": 100.0}
    return RecoveryState(
        dict(default_rates if rates is None else rates),
        dict(default_thresholds if thresholds is None else thresholds),
        **over)


# --------------------------------------------------------------------------- #
# 多资源联动恢复
# --------------------------------------------------------------------------- #
def test_three_resources_recover_at_own_rates():
    rs = _three()
    result = rs.tick(0.1)
    assert isinstance(result, dict)
    assert rs.values() == {"hp": pytest.approx(1.0),
                           "stam": pytest.approx(2.0),
                           "poise": pytest.approx(0.5)}
    assert all(isinstance(v, float) for v in rs.values().values())
    assert result == rs.values()


def test_chinese_resource_names_supported():
    rs = RecoveryState({"生命": 8.0, "耐力": 12.0, "架势": 4.0},
                       {"生命": 50.0, "耐力": 50.0, "架势": 50.0})
    rs.tick(0.25)
    assert rs.values() == {"生命": pytest.approx(2.0),
                           "耐力": pytest.approx(3.0),
                           "架势": pytest.approx(1.0)}


def test_each_resource_clamped_to_cap_within_1e_9():
    rs = _three(thresholds={"hp": 100.0, "stam": 80.0, "poise": 35.0})
    rs.tick(1e6)  # 远超任何阈值
    caps = {"hp": 100.0, "stam": 80.0, "poise": 35.0}
    for name, cap in caps.items():
        assert rs.values()[name] == pytest.approx(cap, abs=EPS)
        assert rs.values()[name] <= cap + 1e-9


def test_recovery_is_monotonic_and_never_overshoots_sequence():
    rs = _three(thresholds={"hp": 10.0, "stam": 7.0, "poise": 3.0})
    prev = {"hp": 0.0, "stam": 0.0, "poise": 0.0}
    for _ in range(500):
        rs.tick(0.07)
        cur = rs.values()
        for k in cur:
            assert cur[k] >= prev[k] - EPS
            assert cur[k] <= {"hp": 10.0, "stam": 7.0, "poise": 3.0}[k] + 1e-9
        prev = cur


# --------------------------------------------------------------------------- #
# 阈值退出
# --------------------------------------------------------------------------- #
def test_recovery_continues_before_threshold():
    rs = _three(rates={"hp": 10.0}, thresholds={"hp": 100.0})
    rs.tick(9.9)
    assert rs.recovering() is True
    assert rs.triggered() is None
    assert rs.phase() == "recovery"


def test_reaching_threshold_exits_recovery():
    rs = _three(rates={"hp": 10.0}, thresholds={"hp": 100.0})
    rs.tick(9.9)
    rs.tick(0.1)  # 恰好 100
    assert rs.recovering() is False
    assert rs.phase() == "exited"
    assert rs.triggered() == "hp"
    event = rs.last_exit()
    assert event["resource"] == "hp"
    assert event["reached"] == ["hp"]
    assert event["values"]["hp"] == pytest.approx(100.0, abs=EPS)


def test_any_resource_threshold_exits():
    rs = _three(rates={"hp": 1.0, "stam": 20.0},
                thresholds={"hp": 1000.0, "stam": 100.0})
    rs.tick(5.0)
    assert rs.recovering() is False
    assert rs.triggered() == "stam"


def test_exited_state_is_latched():
    rs = _three(rates={"hp": 10.0}, thresholds={"hp": 100.0})
    rs.tick(100.0)
    frozen = dict(rs.values())
    rs.tick(50.0)
    assert rs.values() == frozen
    assert rs.recovering() is False


# --------------------------------------------------------------------------- #
# 受击中断 + 冷却
# --------------------------------------------------------------------------- #
def test_hit_interrupts_immediately_and_enters_cooldown():
    rs = _three(cooldown=1.0)
    rs.tick(0.5)
    before = dict(rs.values())
    rs.hit()
    assert rs.recovering() is False
    assert rs.phase() == "cooldown"
    assert rs.cooldown_remaining() == pytest.approx(1.0)
    assert rs.cooldown_duration() == pytest.approx(1.0)
    assert rs.values() == before  # 受击不消耗资源
    assert rs.hit_count() == 1


def test_cooldown_freezes_recovery_and_expires_then_resumes():
    rs = _three(cooldown=1.0)
    rs.tick(0.5)
    before = dict(rs.values())
    rs.hit()
    rs.tick(0.2)
    assert rs.cooldown_remaining() == pytest.approx(0.8)
    assert rs.values() == before          # 冷却中冻结
    assert rs.recovering() is False
    rs.tick(0.8)                          # 走满冷却
    assert rs.cooldown_remaining() == 0.0
    assert rs.phase() == "recovery"
    assert rs.recovering() is True
    assert rs.values() == before          # 到期 tick 不补恢复
    rs.tick(0.1)
    assert rs.values()["hp"] == pytest.approx(6.0)
    assert rs.values()["stam"] == pytest.approx(12.0)
    assert rs.values()["poise"] == pytest.approx(3.0)


def test_cooldown_boundary_and_rehit_refresh():
    rs = _three(rates={"hp": 1.0}, thresholds={"hp": 1000.0}, cooldown=0.3)
    rs.hit()
    rs.tick(0.299)
    assert rs.phase() == "cooldown"
    rs.tick(0.001 + 1e-13)
    assert rs.phase() == "recovery"
    rs.hit()
    assert rs.cooldown_remaining() == pytest.approx(0.3)


# --------------------------------------------------------------------------- #
# 同帧优先级
# --------------------------------------------------------------------------- #
def test_priority_defaults_to_insertion_order():
    rs = _three()
    assert isinstance(rs.priority(), list)
    assert rs.priority() == ["hp", "stam", "poise"]


def test_same_frame_multiple_thresholds_exit_by_priority():
    rs = _three()  # 三资源阈值均 100，速率 10/20/5 -> 一帧全部越过
    rs.tick(100.0)
    assert rs.triggered() == "hp"
    assert rs.last_exit()["reached"] == ["hp", "stam", "poise"]
    assert rs.recovering() is False


def test_priority_follows_construction_order():
    rs = RecoveryState({"poise": 30.0, "stam": 20.0, "hp": 10.0},
                       {"poise": 100.0, "stam": 100.0, "hp": 100.0})
    assert rs.priority() == ["poise", "stam", "hp"]
    rs.tick(100.0)
    assert rs.triggered() == "poise"


def test_explicit_priority_overrides_order():
    rs = _three(priority=["poise", "hp", "stam"])
    rs.tick(100.0)
    assert rs.priority() == ["poise", "hp", "stam"]
    assert rs.triggered() == "poise"
    assert rs.last_exit()["reached"] == ["poise", "hp", "stam"]


def test_partial_same_frame_reached_uses_priority_among_reached():
    rs = _three(rates={"hp": 10.0, "stam": 20.0, "poise": 30.0},
                thresholds={"hp": 1000.0, "stam": 100.0, "poise": 100.0},
                priority=["hp", "poise", "stam"])
    rs.tick(5.0)  # stam/poise 达，hp 未达
    event = rs.last_exit()
    assert event["reached"] == ["poise", "stam"]
    assert event["resource"] == "poise"


# --------------------------------------------------------------------------- #
# 报错可区分
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("bad", [0.0, -1.0, float("nan"), float("inf"), "10", None, True])
def test_invalid_rates_raise_rate_error(bad):
    with pytest.raises(RateError):
        RecoveryState({"hp": bad}, {"hp": 1.0})
    assert issubclass(RateError, ValueError)


@pytest.mark.parametrize("bad", [0.0, -1.0, float("nan"), float("inf"), "10", None, True])
def test_invalid_thresholds_raise_threshold_error(bad):
    with pytest.raises(ThresholdError):
        RecoveryState({"hp": 1.0}, {"hp": bad})
    assert issubclass(ThresholdError, ValueError)


def test_empty_maps_and_wrong_types_distinguished():
    with pytest.raises(RateError):
        RecoveryState({}, {"hp": 1.0})
    with pytest.raises(ThresholdError):
        RecoveryState({"hp": 1.0}, {})
    with pytest.raises(RateError):
        RecoveryState(["hp"], {"hp": 1.0})
    with pytest.raises(ThresholdError):
        RecoveryState({"hp": 1.0}, ["hp"])


def test_error_types_are_distinct_and_value_error_subclasses():
    assert RateError is not ThresholdError
    assert RateError is not CooldownError
    assert ThresholdError is not CooldownError
    assert all(issubclass(e, RecoveryStateError) for e in (RateError, ThresholdError, CooldownError))
    assert all(issubclass(e, ValueError) for e in (RateError, ThresholdError, CooldownError))


@pytest.mark.parametrize("bad_cd", [0.0, -0.5, float("nan"), "1"])
def test_invalid_cooldown_raises_cooldown_error(bad_cd):
    with pytest.raises(CooldownError):
        RecoveryState({"hp": 1.0}, {"hp": 10.0}, cooldown=bad_cd)


def test_key_mismatch_raises_recovery_state_error():
    with pytest.raises(RecoveryStateError):
        RecoveryState({"hp": 1.0}, {"stam": 2.0})


@pytest.mark.parametrize("bad_dt", [float("nan"), float("inf"), -1.0, "0.1", None, True])
def test_invalid_tick_dt_raises_value_error_without_mutation(bad_dt):
    rs = RecoveryState({"hp": 1.0}, {"hp": 100.0})
    with pytest.raises(ValueError):
        rs.tick(bad_dt)
    assert rs.values() == {"hp": 0.0}


def test_invalid_construction_does_not_pollute_shared_state():
    good = RecoveryState({"hp": 10.0}, {"hp": 100.0})
    good.tick(0.1)
    with pytest.raises(RateError):
        RecoveryState({}, {"hp": 1.0})
    with pytest.raises(ThresholdError):
        RecoveryState({"hp": 1.0}, {})
    assert RecoveryState({"hp": 10.0}, {"hp": 100.0}).values() == {"hp": 1.0}


# --------------------------------------------------------------------------- #
# 共享状态约定 / 确定性 / 性能 / 类型
# --------------------------------------------------------------------------- #
def test_class_shared_state_across_instances():
    a = RecoveryState({"hp": 10.0, "stam": 20.0}, {"hp": 100.0, "stam": 100.0})
    a.tick(0.1)
    b = RecoveryState({"hp": 10.0, "stam": 20.0}, {"hp": 100.0, "stam": 100.0})
    assert b.values() == {"hp": 1.0, "stam": 2.0}
    # 冒烟用例同款跨实例模式
    RecoveryState.reset()
    RecoveryState({"hp": 10.0, "stam": 20.0}, {"hp": 100.0, "stam": 100.0}).tick(100.0)
    assert RecoveryState({"hp": 10.0, "stam": 20.0},
                        {"hp": 100.0, "stam": 100.0}).recovering() is False


def test_reset_restores_fresh_state():
    rs = _three()
    rs.tick(100.0)
    assert rs.recovering() is False
    RecoveryState.reset()
    fresh = RecoveryState({"hp": 10.0}, {"hp": 100.0})
    assert fresh.values() == {"hp": 0.0}
    assert fresh.recovering() is True


def test_deterministic_across_runs():
    seq = [(0.1, "t"), (0.2, "t"), (None, "h"), (0.3, "t"), (1.0, "t"), (0.05, "t")]

    def run():
        RecoveryState.reset()
        rs = RecoveryState({"hp": 10.0, "stam": 20.0}, {"hp": 100.0, "stam": 100.0})
        for dt, kind in seq:
            if kind == "t":
                rs.tick(dt)
            else:
                rs.hit()
        return rs.state()

    assert run() == run()


def test_performance_100k_updates_under_400ms():
    rs = RecoveryState({"hp": 10.0, "stam": 20.0, "poise": 5.0},
                       {"hp": 1e18, "stam": 1e18, "poise": 1e18})
    for _ in range(1000):
        rs.tick(0.001)
    t0 = time.perf_counter()
    for _ in range(100_000):
        rs.tick(0.001)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert elapsed_ms < 400.0, "100k ticks took %.1f ms" % elapsed_ms


def test_return_type_contract():
    rs = _three()
    assert isinstance(rs.tick(0.1), dict)
    assert isinstance(rs.values(), dict)
    assert all(isinstance(v, float) for v in rs.values().values())
    assert isinstance(rs.recovering(), bool)
    assert isinstance(rs.priority(), list)
    assert all(isinstance(x, str) for x in rs.priority())
    assert isinstance(rs.phase(), str)
    assert isinstance(rs.cooldown_remaining(), float)
    assert isinstance(rs.cooldown_duration(), float)
