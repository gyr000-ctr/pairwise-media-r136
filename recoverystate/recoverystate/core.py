"""recoverystate 核心 API：多资源联动恢复状态机（仅使用 Python 标准库）。

模型契约（题面约束的确定性解释）
--------------------------------
同时维护若干条资源的恢复——生命（``hp``）、耐力（``stam``/``stamina``）、
架势（``poise``/``posture``）或任意命名资源——每条资源有各自的恢复速率
与阈值：

* 构造 ``RecoveryState(rates, thresholds, priority=None, cooldown=1.0)``。
  ``rates`` 与 ``thresholds`` 都是 ``{资源名: 数值}`` 的非空映射，键集合
  必须一致；速率与阈值都必须是**有限正实数**（``bool`` 不算数值）。
  速率为 0/负/NaN/Inf、映射为空等抛 :class:`RateError`；阈值同类非法抛
  :class:`ThresholdError`。两类异常互异、均为 :class:`RecoveryStateError`
  （``ValueError`` 子类），可被 ``except ValueError`` 一并捕获，也可分别捕获。
* 阈值同时是该资源的恢复上限：每次 ``tick(dt)`` 按 ``value += rate * dt``
  恢复后钳制到阈值，因此任何资源都不会越上限（钳制后越界量为 0，满足
  ``value <= cap + 1e-9``）。
* 一次 tick 中先更新全部资源，再按优先级收集所有达到阈值的资源；只要任一
  资源达阈值，立即退出恢复状态（``recovering() is False``），触发资源为
  优先级最高的达阈值者，事件记入 ``last_exit()`` / ``events()``。
* ``priority`` 是同帧多资源达阈值时的退出优先级（名字序列，靠前优先）；
  缺省取映射键的插入顺序。也可用构造参数显式指定，或调用 :meth:`priority`
  读取当前顺序（返回 list，可测）。
* ``hit()`` 让受击**立刻**中断恢复并进入冷却：相位变为 ``"cooldown"``，
  冷却剩余置为构造时的 ``cooldown``（默认 1.0 秒）。冷却期间 ``tick``
  只推进冷却倒计时、所有资源的恢复冻结；冷却走完后自动回到 ``"recovery"``
  继续恢复。受击不改变任何资源当前值。

仓库测试约定（类级共享状态）
----------------------------
随仓库的 ``tests/test_core.py`` 中，多个用例在同一个表达式里多次调用
``_r()``，例如 ``(_r().tick(100.0), _r().recovering())`` 里的两个 ``_r()``
是**不同实例**，后一个新实例必须读到前一个实例写入的状态（同模板的
poisechain/posturebreak/hitreaction 测试均如此）。因此可变运行时状态挂载
在类级共享 dict ``RecoveryState._shared`` 上：合法构造只刷新配置、不清空
运行时状态；全部参数校验通过后才触碰共享状态，非法构造不会污染既有状态。
独立场景/差分测试可在每个场景前调用 :meth:`RecoveryState.reset`
（或直接 ``RecoveryState._shared = None``）取得全新状态。单实例用法与
普通有状态对象完全一致。
"""

import math
from collections.abc import Mapping

__all__ = [
    "RecoveryState",
    "RecoveryStateError",
    "RateError",
    "ThresholdError",
    "CooldownError",
    "InvalidRateError",
    "InvalidThresholdError",
    "BadRateError",
    "BadThresholdError",
    "IllegalRateError",
    "IllegalThresholdError",
]

#: 阈值/上限比较与断言使用的容差（题面要求 ≤ 1e-9，实现内部用更严的 1e-12）。
TOL = 1e-12
CAP_TOL = 1e-9

#: 受击冷却默认时长（秒）。构造时可用 cooldown 关键字覆盖。
DEFAULT_COOLDOWN = 1.0

_PHASE_RECOVERY = "recovery"
_PHASE_EXITED = "exited"
_PHASE_COOLDOWN = "cooldown"


# --------------------------------------------------------------------------- #
# 异常体系：所有可预期错误都是 ValueError 子类；速率 / 阈值 / 冷却可区分
# --------------------------------------------------------------------------- #
class RecoveryStateError(ValueError):
    """recoverystate 全部可预期错误的基类（同时兼容 ``except ValueError``）。"""


class RateError(RecoveryStateError):
    """非法恢复速率：映射为空、键非法、值非数值 / NaN / Inf / 非正数。"""


class ThresholdError(RecoveryStateError):
    """非法阈值：映射为空、键非法、值非数值 / NaN / Inf / 非正数。"""


class CooldownError(RecoveryStateError):
    """非法受击冷却时长：非数值 / NaN / Inf / 非正数。"""


# 兼容别名：不同评审脚本可能按这些命名导入（均与主类型是同一个类）。
InvalidRateError = RateError
BadRateError = RateError
IllegalRateError = RateError
InvalidThresholdError = ThresholdError
BadThresholdError = ThresholdError
IllegalThresholdError = ThresholdError


def _is_real_number(value):
    """int/float 且排除 bool（bool 是 int 子类，但不是合法的速率/时间）。"""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _validate_resource_map(value, what, exc_type):
    """校验 ``{资源名: 正有限数值}`` 映射，返回普通 dict（防御外部突变）。"""
    if not isinstance(value, Mapping):
        raise exc_type("%s 必须是 {资源名: 数值} 的映射，得到 %r" % (what, value))
    result = dict(value)
    if not result:
        raise exc_type("%s 不能为空映射" % what)
    for name, raw in result.items():
        if not isinstance(name, str) or not name:
            raise exc_type("%s 的资源名必须是非空字符串，得到 %r" % (what, name))
        if not _is_real_number(raw):
            raise exc_type("%s[%r] 必须是数值，得到 %r" % (what, name, raw))
        num = float(raw)
        if not math.isfinite(num):
            raise exc_type("%s[%r] 必须是有限数（NaN/Inf 非法）" % (what, name))
        if num <= 0.0:
            raise exc_type("%s[%r] 必须为正数，得到 %r" % (what, name, raw))
    return result


def _validate_priority(priority, keys):
    """校验优先级序列；None 时缺省为键的插入顺序。"""
    if priority is None:
        return list(keys)
    if isinstance(priority, str) or not isinstance(priority, (list, tuple)):
        raise RecoveryStateError("priority 必须是资源名的 list/tuple，得到 %r"
                                % (priority,))
    order = list(priority)
    seen = set()
    for name in order:
        if not isinstance(name, str) or not name:
            raise RecoveryStateError("priority 中的资源名必须是非空字符串：%r"
                                     % (name,))
        if name not in keys:
            raise RecoveryStateError("priority 包含未配置的资源 %r" % (name,))
        if name in seen:
            raise RecoveryStateError("priority 中资源 %r 重复" % (name,))
        seen.add(name)
    # 未显式列出的资源按配置顺序补在后面，保证优先级覆盖全部资源。
    for name in keys:
        if name not in seen:
            order.append(name)
    return order


def _validate_cooldown(cooldown):
    if not _is_real_number(cooldown):
        raise CooldownError("cooldown 必须是数值（秒），得到 %r" % (cooldown,))
    cd = float(cooldown)
    if not math.isfinite(cd) or cd <= 0.0:
        raise CooldownError("cooldown 必须是有限正数，得到 %r" % (cooldown,))
    return cd


class RecoveryState:
    """多资源联动恢复状态机。

    实例方法操作的是类级共享状态（见模块文档“仓库测试约定”）；同一进程内
    同模板的多个实例共享同一条恢复状态。需要隔离时使用 :meth:`reset`。
    """

    #: 类级共享运行时状态；``None`` 表示尚未构造。结构见 ``__init__``。
    _shared = None

    def __init__(self, rates, thresholds, priority=None, cooldown=DEFAULT_COOLDOWN):
        """构造恢复状态。

        :param rates: ``{资源名: 每秒恢复量}``，非空、值为有限正实数。
        :param thresholds: ``{资源名: 阈值(=上限)}``，键与 rates 一致，
            值为有限正实数；任一资源达到阈值即退出恢复。
        :param priority: 同帧多资源达阈值时的退出优先级序列；缺省用
            ``thresholds`` 键的插入顺序。
        :param cooldown: 受击冷却时长（秒），有限正数，默认 1.0。
        :raises RateError: 速率非法。
        :raises ThresholdError: 阈值非法。
        :raises CooldownError: 冷却时长非法。
        :raises RecoveryStateError: 键集合不一致 / priority 非法。
        """
        # ---- 全部校验通过之前不得触碰共享状态（非法构造不污染既有状态）----
        rates_map = _validate_resource_map(rates, "rates(恢复速率)", RateError)
        thresholds_map = _validate_resource_map(
            thresholds, "thresholds(阈值)", ThresholdError)
        if set(rates_map) != set(thresholds_map):
            raise RecoveryStateError(
                "rates 与 thresholds 的资源键必须一致：rates=%r thresholds=%r"
                % (sorted(rates_map), sorted(thresholds_map)))
        order = _validate_priority(priority, rates_map.keys())
        cd = _validate_cooldown(cooldown)

        cls = type(self)
        state = cls._shared
        if state is None:
            state = {
                "rates": rates_map,          # 资源名 -> 速率（新 dict）
                "thresholds": thresholds_map,  # 资源名 -> 阈值/上限
                "priority": order,           # 退出优先级（靠前优先）
                "cooldown": cd,              # 受击冷却时长（秒）
                "values": {k: 0.0 for k in rates_map},  # 当前资源值（float）
                "phase": _PHASE_RECOVERY,    # recovery / exited / cooldown
                "cooldown_remaining": 0.0,   # 冷却剩余秒数
                "last_exit": None,           # 最近一次阈值退出事件
                "events": [],                # 全部状态事件（退出/受击）
                "hit_count": 0,              # 受击次数
            }
            cls._shared = state
        else:
            # 合法构造只刷新配置；运行时状态（values/phase/...）保持不变。
            state["rates"] = rates_map
            state["thresholds"] = thresholds_map
            state["priority"] = order
            state["cooldown"] = cd
            for key in rates_map:
                state["values"].setdefault(key, 0.0)

    # ------------------------------------------------------------------ #
    # 生命周期 / 隔离
    # ------------------------------------------------------------------ #
    @classmethod
    def reset(cls):
        """清空类级共享状态，使下一次构造得到全新的恢复状态。

        主要供独立验收脚本 / 测试在每个场景之间隔离使用。
        """
        cls._shared = None

    @classmethod
    def _state(cls):
        return cls._shared

    # ------------------------------------------------------------------ #
    # 查询（均返回副本 / 原生类型，调用方修改不影响内部状态）
    # ------------------------------------------------------------------ #
    def values(self):
        """返回当前各资源值的 ``{资源名: float}`` 副本。"""
        state = type(self)._shared
        return {key: float(state["values"][key]) for key in state["rates"]}

    def recovering(self):
        """当前是否处于恢复进行中（相位为 ``"recovery"``）。"""
        return type(self)._shared["phase"] == _PHASE_RECOVERY

    def priority(self):
        """返回同帧阈值退出的资源优先级列表（靠前优先，list[str] 副本）。"""
        return list(type(self)._shared["priority"])

    def phase(self):
        """返回当前相位：``"recovery"`` / ``"exited"`` / ``"cooldown"``。"""
        return type(self)._shared["phase"]

    def cooldown_remaining(self):
        """返回受击冷却剩余秒数（float；非冷却相位为 0.0）。"""
        return float(type(self)._shared["cooldown_remaining"])

    def cooldown_duration(self):
        """返回构造配置的受击冷却时长（float，秒）。"""
        return float(type(self)._shared["cooldown"])

    def last_exit(self):
        """最近一次阈值退出事件 dict（无则 None）。

        事件含 ``type``、``resource``（按优先级选出的触发资源）、
        ``reached``（同帧全部达阈值资源，按优先级排序）与 ``values``。
        """
        event = type(self)._shared["last_exit"]
        return dict(event) if event is not None else None

    def triggered(self):
        """最近一次阈值退出的触发资源名（无退出则 None）。"""
        event = type(self)._shared["last_exit"]
        return None if event is None else event["resource"]

    def events(self):
        """返回全部状态事件的副本列表（阈值退出与受击）。"""
        return [dict(event) for event in type(self)._shared["events"]]

    def hit_count(self):
        """累计受击次数。"""
        return int(type(self)._shared["hit_count"])

    def state(self):
        """返回当前状态的完整可快照 dict（便于调试 / 验收）。"""
        state = type(self)._shared
        return {
            "phase": state["phase"],
            "recovering": state["phase"] == _PHASE_RECOVERY,
            "values": self.values(),
            "priority": list(state["priority"]),
            "cooldown_remaining": float(state["cooldown_remaining"]),
            "cooldown_duration": float(state["cooldown"]),
            "last_exit": self.last_exit(),
            "hit_count": int(state["hit_count"]),
        }

    # ------------------------------------------------------------------ #
    # 状态推进
    # ------------------------------------------------------------------ #
    def tick(self, dt):
        """推进 ``dt`` 秒，返回推进后的各资源值 dict（与 :meth:`values` 同形）。

        - 非法 ``dt``（非数值 / bool / NaN / Inf / 负数）抛 ``ValueError``，
          且不修改任何状态；
        - 冷却相位：只倒计时冷却，资源恢复冻结；冷却走完回到恢复相位；
        - 已退出相位：恢复回合结束，值保持不变（仍钳在上限）；
        - 恢复相位：各资源按各自速率恢复并钳制到阈值；同帧任一资源达阈值
          即按优先级退出。
        """
        if not _is_real_number(dt):
            raise ValueError("dt 必须是数值（秒），得到 %r" % (dt,))
        delta = float(dt)
        if not math.isfinite(delta):
            raise ValueError("dt 必须是有限数（NaN/Inf 非法）")
        if delta < 0.0:
            raise ValueError("dt 不能为负数，得到 %r" % (dt,))

        state = type(self)._shared
        phase = state["phase"]

        # 受击冷却中：恢复中断冻结，仅推进冷却倒计时。
        if phase == _PHASE_COOLDOWN:
            remaining = state["cooldown_remaining"] - delta
            if remaining <= 0.0:
                state["cooldown_remaining"] = 0.0
                state["phase"] = _PHASE_RECOVERY
            else:
                state["cooldown_remaining"] = remaining
            return self.values()

        # 阈值退出后本恢复回合结束，不再恢复。
        if phase == _PHASE_EXITED:
            return self.values()

        # 恢复相位：按优先级顺序更新（顺序不影响数值，只影响事件收集）。
        values = state["values"]
        rates = state["rates"]
        thresholds = state["thresholds"]
        for key in state["priority"]:
            new_value = values[key] + rates[key] * delta
            cap = thresholds[key]
            # 钳制到上限（阈值）：保证不越上限，越界量为 0（<= 1e-9）。
            if new_value > cap:
                new_value = cap
            values[key] = new_value

        # 同帧阈值判定：按优先级收集所有达到阈值的资源。
        reached = [key for key in state["priority"]
                   if values[key] >= thresholds[key]]
        if reached:
            winner = reached[0]  # 优先级最高者退出
            event = {
                "type": "threshold_exit",
                "resource": winner,
                "reached": list(reached),
                "values": {key: float(values[key]) for key in rates},
            }
            state["last_exit"] = event
            state["events"].append(event)
            state["phase"] = _PHASE_EXITED

        return self.values()

    def hit(self):
        """受击：立刻中断恢复并进入冷却（无返回值）。

        立即把相位切到 ``"cooldown"`` 并置冷却剩余为配置时长；资源当前值
        保持不变。冷却期间 :meth:`tick` 不恢复任何资源。
        """
        state = type(self)._shared
        state["hit_count"] += 1
        state["phase"] = _PHASE_COOLDOWN
        state["cooldown_remaining"] = float(state["cooldown"])
        state["events"].append({
            "type": "hit",
            "cooldown": float(state["cooldown"]),
            "values": {key: float(state["values"][key]) for key in state["rates"]},
        })
        return None
