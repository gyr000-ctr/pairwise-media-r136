"""hitreaction 题面硬约束的规范测试（与 tests/test_core.py 的冒烟用例互补）。

逐条验证题面约束（独立 oracle 写在本文件内，不引用包的内部实现）：

* 部位权重归一化后和为 1（<= 1e-12），归一化比例与原始权重一致；
* 必须按受击部位权重选取反应动画（内置部位画像 + 通用回退），并按
  ``权重 * 反应曲线(power) * decay**连续次数`` 叠加；
* 批量叠加结果与“逐次累加（带钳制）”的独立 oracle 一致（<= 1e-12），
  且与逐次调用 ``hit`` 的实例结果一致；
* 叠加始终钳制在 ``[0, cap]``；饱和后继续受击保持上限，tick 恢复序列
  单调不增、无振荡（符号变化次数为 0）；
* 同一部位连续受击的增量按衰减因子几何递减（严格单调 + 比例关系），
  切换部位后计数重置；
* 10 万次 tick 更新 <= 400 ms（本机实测约 30 ms）；
* 非法部位（UnknownPartError）与非法权重（InvalidWeightError）抛出
  可区分的异常类型，且都兼容 ValueError；非法力度 / 上限 / 衰减 / 步长
  各有独立异常；
* 实例之间状态隔离、确定性、类型契约。

仅使用 Python 标准库 + pytest；被测包 hitreaction 本身也只使用标准库。
"""

import math
import random
import time

import pytest

import hitreaction
from hitreaction import (
    HitReaction,
    HitReactionError,
    UnknownPartError,
    InvalidPartError,
    PartNotFoundError,
    InvalidWeightError,
    WeightError,
    InvalidPowerError,
    PowerError,
    InvalidCapError,
    InvalidDecayError,
    InvalidTimeError,
    reaction_curve,
    overlay_reactions,
    reaction_overlay,
)


# ---------------------------------------------------------------------------
# 独立 oracle：按题面公式手工实现的逐次钳制累加（与包实现无共享代码）
# ---------------------------------------------------------------------------
GENERIC_K = 1.0          # 未在画像表中的已注册部位使用通用曲线 k=1
HEAD_K = 0.5             # 与包内 PART_PROFILES 的 head 画像一致
BODY_K = 0.9             # 与包内 PART_PROFILES 的 body 画像一致


def oracle_curve(power, k):
    return power / (power + k)


def oracle_overlay(raw_parts, cap, events, decay=0.5, gain=1.0,
                   curve_k=None):
    """独立的逐次累加（带钳制）参考实现。

    返回 ``(final_value, deltas)``；``curve_k`` 为 {部位: k} 覆盖表，
    未列出的部位用 GENERIC_K。
    """
    total = sum(raw_parts.values())
    weights = {p: w / total for p, w in raw_parts.items()}
    k_map = curve_k or {}
    last_part = None
    streak = 0
    value = 0.0
    deltas = []
    for part, power in events:
        if part == last_part:
            streak += 1
        else:
            last_part = part
            streak = 0
        k = k_map.get(part, GENERIC_K)
        delta = (weights[part] * oracle_curve(power, k)
                 * gain * (decay ** streak))
        value = min(cap, max(0.0, value + delta))
        deltas.append(delta)
    return value, deltas


def make_events(seed, parts, n=200, power_range=(0.01, 5.0)):
    rnd = random.Random(seed)
    names = list(parts)
    return [(rnd.choice(names), rnd.uniform(*power_range)) for _ in range(n)]


# ---------------------------------------------------------------------------
# 1. 部位权重：归一化、和为 1、比例正确、返回副本
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("raw", [
    {"head": 1.5, "body": 1.0},
    {"a": 1.0},
    {"p0": 1, "p1": 2, "p2": 3, "p3": 4},
    {"x": 0.1, "y": 0.2, "z": 0.3},
    {"head": 100.0, "body": 1.0, "limb": 1.0},
])
def test_weights_sum_to_one(raw):
    hr = HitReaction(raw, 10.0)
    w = hr.weights()
    assert isinstance(w, dict)
    assert abs(sum(w.values()) - 1.0) <= 1e-12
    total = sum(raw.values())
    for name, rw in raw.items():
        assert abs(w[name] - rw / total) <= 1e-12 * max(1.0, rw / total)


def test_weights_returns_independent_copy():
    hr = HitReaction({"head": 1.5, "body": 1.0}, 2.0)
    w1 = hr.weights()
    w1["head"] = 999.0
    w1["new"] = 1.0
    w2 = hr.weights()
    assert w2["head"] < 1.0
    assert "new" not in w2
    assert abs(sum(w2.values()) - 1.0) <= 1e-12
    assert hr.weight("head") == w2["head"]


def test_public_fixture_normalization():
    hr = HitReaction({"head": 1.5, "body": 1.0}, 2.0)
    w = hr.weights()
    assert abs(w["head"] - 0.6) < 1e-12
    assert abs(w["body"] - 0.4) < 1e-12


# ---------------------------------------------------------------------------
# 2. 非法部位 vs 非法权重：可区分报错
# ---------------------------------------------------------------------------
def test_unknown_part_raises_distinct_error():
    hr = HitReaction({"head": 1.5, "body": 1.0}, 2.0)
    with pytest.raises(UnknownPartError):
        hr.hit("zz", 1.0)
    with pytest.raises(UnknownPartError):
        hr.hit(None, 1.0)
    with pytest.raises(UnknownPartError):
        hr.animation("zz")
    # 兼容冒烟测试的 ValueError 捕获方式。
    with pytest.raises(ValueError):
        hr.hit("missing", 1.0)


@pytest.mark.parametrize("bad_parts", [
    {"head": -1.0},
    {"head": float("nan")},
    {"head": float("inf")},
    {"head": -float("inf")},
    {"head": "heavy"},
    {"head": None},
    {},
    {"head": 0.0, "body": 0.0},
])
def test_invalid_weights_raise_invalid_weight_error(bad_parts):
    with pytest.raises(InvalidWeightError):
        HitReaction(bad_parts, 2.0)
    with pytest.raises(ValueError):
        HitReaction(bad_parts, 2.0)


def test_bad_power_uses_invalid_power_subclass():
    hr = HitReaction({"head": 1.0}, 2.0)
    for bad in (-1.0, -0.01, float("nan"), float("inf"), "1", None):
        with pytest.raises(InvalidPowerError):
            hr.hit("head", bad)
    # InvalidPowerError 属于“非法权重”大类，两类错误互不继承。
    assert issubclass(InvalidPowerError, InvalidWeightError)
    assert not issubclass(UnknownPartError, InvalidWeightError)
    assert UnknownPartError is not InvalidWeightError
    assert issubclass(UnknownPartError, HitReactionError)
    assert issubclass(InvalidWeightError, HitReactionError)
    assert issubclass(HitReactionError, ValueError)
    # 别名可用。
    assert InvalidPartError is UnknownPartError
    assert PartNotFoundError is UnknownPartError
    assert WeightError is InvalidWeightError
    assert PowerError is InvalidPowerError


@pytest.mark.parametrize("bad_cap", [0.0, -1.0, -0.01, float("nan"),
                                      float("inf"), "2", None])
def test_invalid_cap_raises(bad_cap):
    with pytest.raises(InvalidCapError):
        HitReaction({"a": 1.0}, bad_cap)


@pytest.mark.parametrize("bad_decay", [0.0, -0.5, 1.01, 10.0,
                                        float("nan"), float("inf"), "0.5"])
def test_invalid_decay_raises(bad_decay):
    with pytest.raises(InvalidDecayError):
        HitReaction({"a": 1.0}, 2.0, decay=bad_decay)


@pytest.mark.parametrize("bad_dt", [-0.1, float("nan"), "0.1", None])
def test_invalid_dt_raises(bad_dt):
    hr = HitReaction({"a": 1.0}, 2.0)
    with pytest.raises(InvalidTimeError):
        hr.tick(bad_dt)


def test_invalid_construction_does_not_pollute_shared_nothing():
    # 每次构造都是独立实例；非法构造不产生任何全局副作用。
    with pytest.raises(InvalidCapError):
        HitReaction({"a": 1.0}, 0.0)
    hr = HitReaction({"a": 1.0}, 2.0)
    assert hr.value() == 0.0


# ---------------------------------------------------------------------------
# 3. 反应曲线 + 按部位选取反应动画
# ---------------------------------------------------------------------------
def test_reaction_curve_properties():
    assert reaction_curve(0.0, 1.0) == 0.0
    assert abs(reaction_curve(1.0, 1.0) - 0.5) < 1e-15
    vals = [reaction_curve(p, 1.0) for p in (0, 0.1, 0.5, 1, 2, 10, 100)]
    assert all(0.0 <= v < 1.0 for v in vals)
    assert all(vals[i] < vals[i + 1] for i in range(len(vals) - 1))
    # k 越大曲线越迟钝。
    assert reaction_curve(1.0, 0.5) > reaction_curve(1.0, 2.0)


def test_animation_selected_by_part_profile():
    hr = HitReaction({"head": 1.5, "body": 1.0, "zz_unknown": 0.5}, 10.0)
    anims = hr.animations()
    assert isinstance(anims, dict)
    assert anims["head"] == "anim_hit_head"
    assert anims["body"] == "anim_hit_body"
    # 已注册但不在画像表中的部位走通用动画。
    assert anims["zz_unknown"] == "anim_hit_generic"
    assert hr.animation("head") == "anim_hit_head"
    # 别名 / 子串归并到同一档画像（动画选择确定性）。
    hr2 = HitReaction({"HeadLeft": 1.0, "torso_x": 1.0, "armR": 1.0}, 10.0)
    assert hr2.animation("HeadLeft") == "anim_hit_head"
    assert hr2.animation("torso_x") == "anim_hit_body"
    assert hr2.animation("armR") == "anim_hit_limb"
    # 曲线常数与画像一致。
    assert abs(hr.curve("head", 1.0) - 1.0 / (1.0 + HEAD_K)) < 1e-15
    assert abs(hr.curve("body", 1.0) - 1.0 / (1.0 + BODY_K)) < 1e-15


def test_custom_curve_callable():
    calls = []

    def custom(p):
        calls.append(p)
        return min(1.0, p / 2.0)

    hr = HitReaction({"a": 1.0}, 10.0, curve=custom)
    d = hr.hit("a", 1.0)
    assert calls == [1.0]
    assert abs(d - 1.0 * min(1.0, 0.5)) < 1e-15
    with pytest.raises(HitReactionError):
        HitReaction({"a": 1.0}, 10.0, curve="not-callable")


# ---------------------------------------------------------------------------
# 4. 同一部位连续受击：按衰减因子几何递减（单调、可测）
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("decay", [0.3, 0.5, 0.7, 0.9])
def test_same_part_consecutive_hits_decay_geometrically(decay):
    hr = HitReaction({"body": 1.0}, 1000.0, decay=decay)
    power = 1.0
    deltas = [hr.hit("body", power) for _ in range(8)]
    # 严格单调递减（增量本身）。
    assert all(deltas[i + 1] < deltas[i] for i in range(len(deltas) - 1)), \
        deltas
    d0 = deltas[0]
    for n, d in enumerate(deltas):
        assert abs(d - d0 * decay ** n) <= 1e-12 * max(1.0, d0 * decay ** n)
    # 纯计算接口给出同样的公式值。
    for n in range(8):
        assert abs(hr.reaction_amount("body", power, streak=n)
                   - d0 * decay ** n) <= 1e-12
    # 总反应值的逐次增量就是 hit 返回的 delta（cap 远未触发）。
    hr2 = HitReaction({"body": 1.0}, 1000.0, decay=decay)
    prev = 0.0
    for _ in range(8):
        d = hr2.hit("body", power)
        assert abs(hr2.value() - prev - d) <= 1e-12
        prev = hr2.value()


def test_decay_resets_when_part_switches():
    # 两个同权重、同通用画像的部位：首次增量必须相同；
    # body 第二次被衰减，切到 q0 后计数重置，增量回到首次水平。
    hr = HitReaction({"q0": 1.0, "q1": 1.0}, 1000.0, decay=0.5)
    first_q0 = hr.hit("q0", 1.0)
    second_q0 = hr.hit("q0", 1.0)
    first_q1 = hr.hit("q1", 1.0)
    assert second_q0 < first_q0
    assert abs(first_q1 - first_q0) <= 1e-15
    assert hr.streak() == 0  # 最近一次是 q1 的首次


def test_long_same_part_run_monotone_nonincreasing():
    hr = HitReaction({"body": 1.0}, 1e9, decay=0.5)
    prev_delta = math.inf
    prev_value = 0.0
    for _ in range(300):
        d = hr.hit("body", 2.0)
        v = hr.value()
        assert d <= prev_delta + 1e-15          # 增量单调不增
        assert v >= prev_value - 1e-12          # 总值单调不减（未钳制）
        assert math.isfinite(v) and math.isfinite(d)
        prev_delta = d
        prev_value = v
    # 几何级数收敛到有限值（d0 / (1-decay)）。
    d0 = 1.0 * oracle_curve(2.0, BODY_K)
    assert abs(hr.value() - d0 / (1.0 - 0.5)) < 1e-9


# ---------------------------------------------------------------------------
# 5. 叠加 == 逐次累加（带钳制）== 独立 oracle（<= 1e-12）
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("seed,decay,cap", [
    (1, 0.5, 2.0),
    (2, 0.6, 3.5),
    (3, 0.9, 1.0),     # 小上限：大量钳制
    (4, 0.3, 100.0),   # 大上限：几乎不钳制
])
def test_overlay_matches_sequential_and_oracle(seed, decay, cap):
    raw = {"q0": 1.5, "q1": 1.0, "q2": 2.0, "q3": 0.5}
    events = make_events(seed, raw, n=300,
                         power_range=(0.0, 12.0) if cap < 2 else (0.01, 5.0))
    expected, exp_deltas = oracle_overlay(raw, cap, events, decay=decay)

    # 路径 A：实例方法 overlay（内部逐条 hit）。
    hr_overlay = HitReaction(raw, cap, decay=decay)
    got_overlay = hr_overlay.overlay(events)

    # 路径 B：全新实例逐次 hit 再取 value。
    hr_seq = HitReaction(raw, cap, decay=decay)
    ret_deltas = []
    for part, power in events:
        ret_deltas.append(hr_seq.hit(part, power))
    got_seq = hr_seq.value()

    # 路径 C：模块级纯函数入口。
    got_func = overlay_reactions(raw, cap, events, decay=decay)
    assert reaction_overlay is overlay_reactions

    assert abs(got_overlay - expected) <= 1e-12, (got_overlay, expected)
    assert abs(got_seq - expected) <= 1e-12, (got_seq, expected)
    assert abs(got_func - expected) <= 1e-12, (got_func, expected)
    assert abs(got_overlay - got_seq) <= 1e-12
    # 每次 hit 的返回增量与 oracle 逐条一致。
    for a, b in zip(ret_deltas, exp_deltas):
        assert abs(a - b) <= 1e-12 * max(1.0, abs(b))


def test_overlay_with_canonical_part_curves():
    raw = {"head": 1.5, "body": 1.0}
    events = [("head", 1.0), ("body", 1.0), ("head", 10.0),
              ("body", 2.0), ("head", 0.0)]
    k_map = {"head": HEAD_K, "body": BODY_K}
    expected, _ = oracle_overlay(raw, 2.0, events, decay=0.5, curve_k=k_map)
    got = overlay_reactions(raw, 2.0, events, decay=0.5)
    assert abs(got - expected) <= 1e-12


def test_overlay_accepts_mapping_events_and_aliases():
    raw = {"a": 1.0, "b": 1.0}
    events = [{"part": "a", "power": 1.0}, {"part": "b", "power": 1.0}]
    hr = HitReaction(raw, 10.0)
    v1 = hr.overlay(events)
    hr2 = HitReaction(raw, 10.0)
    v2 = hr2.apply_hits(events)
    hr3 = HitReaction(raw, 10.0)
    v3 = hr3.batch(events)
    assert v1 == v2 == v3
    assert v1 > 0.0


def test_overlay_does_not_mutate_input_events():
    events = [("a", 1.0), ("b", 2.0)]
    snapshot = list(events)
    HitReaction({"a": 1.0, "b": 1.0}, 10.0).overlay(events)
    assert events == snapshot


# ---------------------------------------------------------------------------
# 6. 钳制到上限且不得振荡
# ---------------------------------------------------------------------------
def test_value_always_within_cap_under_random_ops():
    rnd = random.Random(42)
    hr = HitReaction({"head": 1.5, "body": 1.0, "q": 2.0}, 2.0, decay=0.6)
    for _ in range(5000):
        choice = rnd.random()
        if choice < 0.6:
            hr.hit(rnd.choice(["head", "body", "q"]),
                   rnd.uniform(0.0, 50.0))
        else:
            hr.tick(rnd.uniform(0.0, 0.05))
        v = hr.value()
        assert isinstance(v, float)
        assert 0.0 - 1e-12 <= v <= 2.0 + 1e-12


def test_saturation_holds_cap_and_tick_decays_monotonically():
    # 用线性曲线让单次大力度立即越过上限，专门验证钳制 / 饱和 / 恢复路径。
    hr = HitReaction({"head": 1.0}, 1.0, decay=0.5, curve=lambda p: p)
    # 一次超大力度直接打满上限（增量 1e6 被钳到 cap=1）。
    hr.hit("head", 1e6)
    assert abs(hr.value() - 1.0) <= 1e-12
    # 饱和后继续受击：值保持在上限（非负增量 + 钳制，不会突破）。
    for _ in range(50):
        hr.hit("head", 100.0)
        assert hr.value() <= 1.0 + 1e-12
    assert abs(hr.value() - 1.0) <= 1e-12

    # tick 序列必须单调不增，且没有任何“上升步”（振荡的直接判据）。
    seq = [hr.value()]
    rnd = random.Random(7)
    for _ in range(300):
        hr.tick(rnd.uniform(0.0, 0.05))
        seq.append(hr.value())
    upward = sum(1 for i in range(1, len(seq)) if seq[i] > seq[i - 1] + 1e-12)
    assert upward == 0, "tick 恢复序列出现上升步（可能振荡）"
    assert all(0.0 <= v <= 1.0 + 1e-12 for v in seq)
    assert seq[-1] < seq[0]  # 确实在恢复，而不是恒定


def test_accumulation_clamps_to_cap_with_default_curve():
    # 默认饱和曲线 + decay=1（不衰减）时，多次受击逐次累加并钳制到上限，
    # 结果与独立 oracle 一致。
    raw = {"a": 1.0}
    cap = 0.3
    events = [("a", 1.0)] * 20
    expected, _ = oracle_overlay(raw, cap, events, decay=1.0)
    assert abs(expected - cap) <= 1e-12
    hr = HitReaction(raw, cap, decay=1.0)
    got = hr.overlay(events)
    assert abs(got - expected) <= 1e-12
    assert hr.value() <= cap + 1e-12


def test_tick_zero_dt_keeps_value_and_recovery_zero_is_constant():
    hr = HitReaction({"a": 1.0}, 5.0, recovery=0.0)
    hr.hit("a", 1.0)
    v = hr.value()  # 默认曲线 p=1,k=1 -> 0.5
    assert 0.0 < v < 5.0
    assert hr.tick(0.0) == v
    for _ in range(20):
        assert hr.tick(0.1) == v  # recovery=0：完全不恢复，恒定不振荡


def test_value_getter_is_pure_and_idempotent():
    hr = HitReaction({"head": 1.0}, 2.0)
    hr.hit("head", 1.0)
    v1 = hr.value()
    v2 = hr.value()
    assert v1 == v2
    assert hr.hit_count() == 1  # value() 不产生副作用


def test_reset_clears_state():
    hr = HitReaction({"head": 1.0, "body": 1.0}, 2.0)
    hr.hit("head", 5.0)
    hr.tick(0.1)
    hr.reset()
    assert hr.value() == 0.0
    assert hr.streak() == 0
    assert hr.last_part() is None
    assert hr.part_values() == {"head": 0.0, "body": 0.0}
    # 重置后仍可正常工作，且衰减计数从 0 重新开始。
    d1 = hr.hit("head", 1.0)
    d2 = hr.hit("head", 1.0)
    assert d2 < d1


# ---------------------------------------------------------------------------
# 7. 性能：10 万次更新 <= 400 ms
# ---------------------------------------------------------------------------
def test_100k_tick_updates_within_400ms():
    hr = HitReaction({"head": 1.5, "body": 1.0}, 2.0)
    hr.hit("head", 1.0)
    for _ in range(2000):  # 预热
        hr.tick(0.001)
    n = 100_000
    t0 = time.perf_counter()
    for _ in range(n):
        hr.tick(0.001)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    print(f"\n[perf] {n} tick 更新耗时 {elapsed_ms:.1f} ms（上限 400 ms）")
    assert elapsed_ms <= 400.0, f"10 万次更新耗时 {elapsed_ms:.1f} ms > 400 ms"


def test_100k_mixed_updates_within_400ms():
    hr = HitReaction({"head": 1.5, "body": 1.0, "q": 2.0}, 5.0, decay=0.5)
    rnd = random.Random(123)
    parts = ["head", "body", "q"]
    n = 100_000
    t0 = time.perf_counter()
    for i in range(n):
        hr.hit(parts[i % 3], rnd.uniform(0.1, 3.0))
        hr.tick(0.001)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    print(f"\n[perf] {n} 次 hit+tick 混合更新耗时 {elapsed_ms:.1f} ms")
    assert elapsed_ms <= 400.0


# ---------------------------------------------------------------------------
# 8. 确定性 / 实例隔离 / 类型契约
# ---------------------------------------------------------------------------
def test_deterministic_across_instances():
    raw = {"head": 1.5, "body": 1.0}
    events = [("head", 1.0), ("body", 2.0), ("head", 0.5)]
    a = HitReaction(raw, 2.0, decay=0.5)
    b = HitReaction(raw, 2.0, decay=0.5)
    assert a.overlay(events) == b.overlay(events)
    assert a.weights() == b.weights()
    assert a.animations() == b.animations()


def test_instances_are_isolated():
    a = HitReaction({"head": 1.0}, 10.0, curve=lambda p: p)
    b = HitReaction({"body": 1.0}, 2.0)
    a.hit("head", 100.0)  # 线性曲线下增量 100，被钳制到 a 的上限 10
    assert abs(a.value() - 10.0) <= 1e-12
    assert b.value() == 0.0
    b.hit("body", 1.0)  # 默认饱和曲线：body k=0.9 -> 0.4... 单部位 w=1
    assert 0.0 < b.value() <= 2.0 + 1e-12
    assert a.value() == 10.0  # b 的操作不影响 a


def test_return_types_contract():
    hr = HitReaction({"head": 1.5, "body": 1.0}, 2.0)
    assert isinstance(hr.hit("head", 1.0), float)
    assert isinstance(hr.value(), float)
    assert isinstance(hr.tick(0.1), float)
    assert isinstance(hr.weights(), dict)
    assert isinstance(hr.animations(), dict)
    assert isinstance(hr.part_values(), dict)
    assert isinstance(hr.snapshot(), dict)
    assert isinstance(hr.decay_factor, float)
    assert isinstance(hr.cap, float)


def test_package_exports():
    assert hitreaction.HitReaction is HitReaction
    for name in ("HitReaction", "UnknownPartError", "InvalidWeightError",
                 "InvalidPowerError", "InvalidCapError", "reaction_curve",
                 "overlay_reactions"):
        assert hasattr(hitreaction, name), name
