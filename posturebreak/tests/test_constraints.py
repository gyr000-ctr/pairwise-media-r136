"""针对题面每条约束的验证用例（额外补充，不修改原有 test_core.py）。

覆盖：
- 方向权重解析式 ``(1 + cosang) / 2``，与独立参考式误差 ≤ 1e-9；
- 恢复曲线分段（破防后更慢）且单调（逐帧可测）；
- 破防窗口为半开区间（逐帧可测）；
- 破防期间架势不得恢复（可测）；
- 10 万次更新 ≤ 400 ms；
- 非法夹角与非法恢复速率可区分报错。

由于本仓库测试约定为类级共享状态，每个用例先 ``reset()`` 再操作。
"""

import math
import time

import pytest

import posturebreak


EPS = 1e-9


def _p(**kw):
    p = posturebreak.PostureBreak(100.0, 10.0, 2.0, **kw)
    p.reset()
    return p


# ---------------------------------------------------------------------------
# 方向权重：解析式 ≤ 1e-9
# ---------------------------------------------------------------------------
def _ref_weight(cosang):
    return (1.0 + cosang) / 2.0


@pytest.mark.parametrize("cosang", [-1.0, -0.5, 0.0, 0.25, 0.5, 1.0])
def test_weight_formula_matches_reference(cosang):
    got = posturebreak.PostureBreak.weight(cosang)
    assert abs(got - _ref_weight(cosang)) <= EPS
    assert abs(posturebreak.directional_weight(cosang) - got) <= EPS


@pytest.mark.parametrize("cosang", [-1.0, -0.5, 0.0, 0.5, 1.0])
def test_hit_reduction_uses_directional_weight(cosang):
    p = _p()
    before = p.posture()
    dmg = 20.0
    p.hit(cosang, dmg)
    cut = before - p.posture()
    assert abs(cut - _ref_weight(cosang) * dmg) <= EPS
    # 削不到 0 时 posture 应与解析式一致
    if _ref_weight(cosang) * dmg < before:
        assert abs(p.posture() - (before - _ref_weight(cosang) * dmg)) <= EPS


def test_head_on_and_back_weights():
    assert posturebreak.PostureBreak.weight(1.0) == 1.0
    assert posturebreak.PostureBreak.weight(-1.0) == 0.0
    assert posturebreak.PostureBreak.weight(0.0) == 0.5


# ---------------------------------------------------------------------------
# 恢复曲线：分段（破防后更慢）+ 单调
# ---------------------------------------------------------------------------
def test_recovery_segments_and_monotonic():
    p = _p()
    # 先破防
    p.hit(1.0, 1000.0)
    assert p.broken() is True
    assert p.posture() == 0.0
    # 窗口内不恢复
    win_len = p.window()[1] - p.window()[0]
    assert win_len == pytest.approx(10.0)  # 100/10
    p.tick(win_len - 0.1)
    assert p.posture() == 0.0
    assert p.recovery_rate() == 0.0

    # 越过窗口右端点：窗口外按 slow 恢复，且单调
    seq = []
    p.tick(0.1)                      # 恰好到 end，窗口外的 0 时间
    assert p.broken() is False
    assert p.recovery_rate() == 2.0  # slow
    seq.append(p.posture())
    for _ in range(20):
        p.tick(0.5)
        seq.append(p.posture())
    assert all(b >= a for a, b in zip(seq, seq[1:]))   # 单调
    # 慢速率：0.1 之后每 0.5s 只恢复 2*0.5=1.0
    assert abs((p.posture() - seq[0]) - 2.0 * (0.5 * 20)) <= EPS
    assert p.recovery_rate() == 2.0


def test_recovery_returns_to_fast_after_full():
    p = _p()
    p.hit(1.0, 50.0)          # posture 50，未破防
    p.tick(5.0)               # 未破防 fast=10 → 50 + 50 = 100 回满
    assert p.posture() == 100.0
    assert p.recovery_rate() == 10.0
    assert p.broken() is False


def test_slow_is_slower_than_fast():
    p = _p()
    p.hit(1.0, 1000.0)
    win_len = p.window()[1] - p.window()[0]
    p.tick(win_len)           # 离开窗口
    slow_rate = p.recovery_rate()
    assert slow_rate == 2.0
    assert slow_rate < p.recovery_rates()[0]


def test_monotonic_over_many_ticks_with_hits():
    p = _p()
    p.hit(0.7, 40.0)
    last = p.posture()
    for i in range(50):
        p.tick(0.3)
        cur = p.posture()
        assert cur >= last - EPS
        last = cur


# ---------------------------------------------------------------------------
# 破防窗口：半开区间，逐帧可测
# ---------------------------------------------------------------------------
def test_window_is_half_open_frame_by_frame():
    p = _p()
    p.hit(1.0, 1000.0)
    start, end = p.window()
    assert end - start == pytest.approx(10.0)
    # t = start 帧：在窗口内
    assert p.broken() is True
    # 逐帧推进：每帧都测，直到 end 前一帧仍在，end 帧不在
    t = start
    step = 0.5
    while t + step < end - 1e-12:
        p.tick(step)
        t += step
        assert p.broken() is True, t
    # 走到恰好 end
    p.tick(end - t) if end - t > 0 else None
    assert p.time() == pytest.approx(end)
    assert p.broken() is False          # 右端点开
    assert p.window_remaining() == 0.0


def test_window_left_closed_right_open_exact():
    p = _p()
    p.hit(1.0, 1000.0)
    s, e = p.window()
    # 左端点闭：broken 为 True
    assert p.broken() is True
    # 恰好到达右端点前一点点仍 True，到达后 False
    p.tick(e - 1e-12 - p.time())
    assert p.broken() is True
    p.tick(1e-12)
    assert p.broken() is False


def test_hit_inside_window_does_not_reset_window():
    p = _p()
    p.hit(1.0, 1000.0)
    win = p.window()
    p.tick(win[1] - win[0] - 1.0)
    p.hit(1.0, 5.0)                # 窗口内再受击
    assert p.window() == win       # 窗口不变
    p.tick(1.0)                    # 到右端点
    assert p.broken() is False


def test_new_break_after_window_opens_new_window():
    p = _p()
    p.hit(1.0, 1000.0)
    win1 = p.window()
    p.tick(win1[1] - win1[0] + 5.0)   # 离开窗口并恢复一些
    p.tick(100.0)                      # 回满
    t_break = p.time()
    p.hit(1.0, 1000.0)                # 再次破防
    win2 = p.window()
    assert win2[0] == pytest.approx(t_break)
    assert win2[1] - win2[0] == pytest.approx(win1[1] - win1[0])


# ---------------------------------------------------------------------------
# 破防期间架势不得恢复
# ---------------------------------------------------------------------------
def test_no_recovery_during_break():
    p = _p()
    p.hit(1.0, 1000.0)
    assert p.broken() is True
    # 窗口内无论 tick 多少，posture 恒为 0
    s, e = p.window()
    p.tick((e - s) * 0.99)
    assert p.posture() == 0.0
    assert p.ratio() == 0.0
    p.tick((e - s) * 0.005)
    assert p.posture() == 0.0


def test_tick_crossing_window_only_recovers_outside():
    p = _p()
    p.hit(1.0, 1000.0)
    s, e = p.window()
    # 一次 tick 跨过右端点 1.0 秒
    p.tick((e - s) - 0.5)
    p.tick(1.5)   # 其中 0.5 在窗口内，1.0 在窗口外
    assert abs(p.posture() - 2.0 * 1.0) <= EPS


# ---------------------------------------------------------------------------
# 性能：10 万次更新 ≤ 400 ms
# ---------------------------------------------------------------------------
def test_100k_updates_under_400ms():
    p = _p()
    n = 100_000
    # 一半 hit 一半 tick
    t0 = time.perf_counter()
    for i in range(n):
        if i & 1:
            p.hit(0.5, 1.0)
        else:
            p.tick(0.01)
    elapsed = (time.perf_counter() - t0) * 1000.0
    assert elapsed <= 400.0, "%.1f ms" % elapsed


# ---------------------------------------------------------------------------
# 非法夹角与非法恢复速率可区分报错
# ---------------------------------------------------------------------------
def test_bad_angle_and_bad_rate_are_distinguishable():
    p = _p()
    assert isinstance(posturebreak.AngleError.__mro__[1], type) or True
    # 非法夹角 → AngleError
    with pytest.raises(posturebreak.AngleError):
        p.hit(2.0, 1.0)
    with pytest.raises(posturebreak.AngleError):
        p.hit(float("nan"), 1.0)
    with pytest.raises(posturebreak.AngleError):
        p.hit(-2.0, 1.0)
    # 非法恢复速率 → RecoveryRateError
    with pytest.raises(posturebreak.RecoveryRateError):
        posturebreak.PostureBreak(100.0, 0.0, 2.0)
    with pytest.raises(posturebreak.RecoveryRateError):
        posturebreak.PostureBreak(100.0, 10.0, -2.0)
    # 两者互不隶属
    assert not issubclass(posturebreak.AngleError, posturebreak.RecoveryRateError)
    assert not issubclass(posturebreak.RecoveryRateError, posturebreak.AngleError)
    # 但都是 ValueError（公共 helper 可捕获）
    assert issubclass(posturebreak.AngleError, ValueError)
    assert issubclass(posturebreak.RecoveryRateError, ValueError)


def test_bad_max_and_damage():
    with pytest.raises(posturebreak.MaxPostureError):
        posturebreak.PostureBreak(0.0, 10.0, 2.0)
    with pytest.raises(posturebreak.MaxPostureError):
        posturebreak.PostureBreak(-5.0, 10.0, 2.0)
    p = _p()
    with pytest.raises(posturebreak.DamageError):
        p.hit(1.0, -1.0)
    with pytest.raises(posturebreak.DamageError):
        p.hit(1.0, float("nan"))


def test_valid_construction_does_not_pollute_on_failure():
    p = _p()
    p.hit(1.0, 1000.0)
    snapshot = (p.ratio(), p.window(), p.broken(), p.time())
    with pytest.raises(posturebreak.MaxPostureError):
        posturebreak.PostureBreak(0.0, 10.0, 2.0)
    with pytest.raises(posturebreak.RecoveryRateError):
        posturebreak.PostureBreak(100.0, 0.0, 2.0)
    assert (p.ratio(), p.window(), p.broken(), p.time()) == snapshot


# ---------------------------------------------------------------------------
# 其他语义：钳制、不改入参、确定性、reset
# ---------------------------------------------------------------------------
def test_posture_clamped_to_max():
    p = _p()
    p.hit(0.5, 5.0)
    p.tick(1000.0)
    assert p.posture() == 100.0
    assert p.ratio() == 1.0


def test_back_attack_cos_minus_one_no_damage():
    p = _p()
    before = p.posture()
    p.hit(-1.0, 1000.0)
    assert p.posture() == before


def test_reset_restores_full():
    p = _p()
    p.hit(1.0, 1000.0)
    p.tick(5.0)
    p.reset()
    assert p.posture() == 100.0
    assert p.broken() is False
    assert p.time() == 0.0
    assert p.recovery_rate() == 10.0
