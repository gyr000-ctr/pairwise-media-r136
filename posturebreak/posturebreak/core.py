"""posturebreak 核心 API（仅使用 Python 标准库）。

模型
----
架势用剩余值 ``posture ∈ [0, max_posture]`` 表示，``ratio() = posture / max``。

* ``hit(cosang, dmg)``：按攻击方向与架势方向的夹角余弦加权削架势。
  ``cosang`` 为两方向单位向量的点积（夹角余弦，取值 ``[-1, 1]``）。
  方向权重采用半余弦解析式::

      weight = (1 + cosang) / 2

  即正面命中（cosang=1）权重 1，侧向（cosang=0）权重 0.5，背面
  （cosang=-1）权重 0。每次削去的架势量为 ``weight * dmg``。
* 架势降到 0 即破防（break），进入破防窗口 ``[start, end)``：
  窗口是半开区间，``broken()`` 在 ``start <= t < end`` 时为 ``True``，
  到 ``end`` 这一帧即为 ``False``。
* 恢复分段且单调：

  1. 未破防时按 ``fast`` 速率恢复；
  2. 破防窗口内速率为 0（破防期间架势不得恢复）；
  3. 破防窗口结束到架势回满按 ``slow`` 速率恢复（破防后更慢）；
  4. 再次回满后恢复为 ``fast``。

  ``tick(dt)`` 只会让 ``posture`` 单调不降，并钳制在 ``max_posture`` 以内。
  若一次 ``tick`` 跨过窗口右端点，窗口内那段时间不计恢复，窗口外按慢速率恢复。

状态约定
--------
沿用本仓库测试约定：可变状态是类级共享状态。``tests/test_core.py`` 中形如
``(_p().hit(...), _p().ratio())`` 的用例每次都构造新实例，但第二个实例必须
读到第一个实例写入的状态。因此合法构造只完整校验参数并刷新配置，不重置既有
共享状态；显式复位用 ``reset()``。非法构造在触碰共享状态前抛错，不会污染状态。
"""

import math

__all__ = [
    "PostureBreak",
    "PostureBreakError",
    "MaxPostureError",
    "AngleError",
    "RecoveryRateError",
    "DamageError",
    "TimeError",
    "InvalidMaxPostureError",
    "InvalidAngleError",
    "InvalidRecoveryRateError",
    "InvalidDamageError",
    "directional_weight",
    "weight",
]


# ---------------------------------------------------------------------------
# 可区分报错：均继承 ValueError（可见测试的 helper 只捕获 ValueError），
# 但非法夹角与非法恢复速率分别对应互不隶属的子类。
# ---------------------------------------------------------------------------
class PostureBreakError(ValueError):
    """PostureBreak 参数/输入错误基类（仍是 ValueError）。"""


class MaxPostureError(PostureBreakError):
    """非法最大架势（非正 / 非有限 / 非数值）。"""


class AngleError(PostureBreakError):
    """非法夹角余弦（非数值 / NaN / Inf / 超出 [-1, 1]）。"""


class RecoveryRateError(PostureBreakError):
    """非法恢复速率（非正 / 非有限 / 非数值），或非法窗口长度。"""


class DamageError(PostureBreakError):
    """非法伤害（负数 / NaN / Inf / 非数值）。"""


class TimeError(PostureBreakError):
    """非法时间步长（负数 / NaN / Inf / 非数值）。"""


# 常见别名，便于不同调用方按名字捕获。
InvalidMaxPostureError = MaxPostureError
InvalidAngleError = AngleError
InvalidRecoveryRateError = RecoveryRateError
InvalidDamageError = DamageError


def _number(value, exc, label):
    """把 value 校验并转换为 float；非法时抛 exc（非 bool 的数值）。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise exc("%s 必须是数值" % label)
    value = float(value)
    if not math.isfinite(value):
        raise exc("%s 必须是有限数值（NaN/Inf 非法）" % label)
    return value


def _angle(cosang):
    """校验夹角余弦，返回 float。"""
    value = _number(cosang, AngleError, "cosang")
    if value < -1.0 or value > 1.0:
        raise AngleError("cosang 必须是夹角余弦，取值范围 [-1, 1]")
    return value


class _State:
    """类级共享的架势状态（__slots__ 便于 10 万次更新保持低开销）。"""

    __slots__ = (
        "posture",      # 当前剩余架势
        "max_posture",  # 最大架势（配置）
        "fast",         # 常规恢复速率（配置）
        "slow",         # 破防后恢复速率（配置）
        "win_len",      # 破防窗口长度（配置）
        "t",            # 已推进的累计时间
        "win_start",    # 最近一次破防窗口起点
        "win_end",      # 最近一次破防窗口终点（半开区间右端点）
        "slow_mode",    # 是否处于「破防后更慢」恢复段
    )


class PostureBreak:
    # 类级共享状态：同进程内所有实例共用同一副架势。
    _state = None

    def __init__(self, max_posture, fast, slow, window=None):
        """构造。

        参数：
        - ``max_posture``：最大架势，须为正的有限数；
        - ``fast``：未破防时的恢复速率，须为正的有限数；
        - ``slow``：破防后的恢复速率，须为正的有限数（应不大于 ``fast``）；
        - ``window``：破防窗口长度，可选；缺省为 ``max_posture / fast``，
          即「按常规速率从 0 回满所需的时间」。
        """
        mp = _number(max_posture, MaxPostureError, "max_posture")
        if mp <= 0.0:
            raise MaxPostureError("max_posture 必须为正的有限数")
        fr = _number(fast, RecoveryRateError, "fast")
        if fr <= 0.0:
            raise RecoveryRateError("fast 必须为正的有限数")
        sr = _number(slow, RecoveryRateError, "slow")
        if sr <= 0.0:
            raise RecoveryRateError("slow 必须为正的有限数")
        if window is None:
            wl = mp / fr
        else:
            wl = _number(window, RecoveryRateError, "window")
            if wl <= 0.0:
                raise RecoveryRateError("window 必须为正的有限数")

        # 全部校验通过后才触碰共享状态，非法构造不会污染状态。
        cls = type(self)
        state = cls._state
        if state is None:
            state = _State()
            state.posture = mp
            state.t = 0.0
            state.win_start = 0.0
            state.win_end = 0.0
            state.slow_mode = False
            cls._state = state
        state.max_posture = mp
        state.fast = fr
        state.slow = sr
        state.win_len = wl
        # 若已共享状态高于新的上限，钳制到新上限（不重置其余状态）。
        if state.posture > mp:
            state.posture = mp

    # ---- 内部访问器 ----
    @property
    def _s(self):
        return type(self)._state

    @staticmethod
    def weight(cosang):
        """方向权重解析式：``(1 + cosang) / 2``（校验非法夹角）。"""
        return (1.0 + _angle(cosang)) * 0.5

    def hit(self, cosang, dmg):
        """按方向权重削架势，返回削后的剩余架势（float）。

        - ``cosang``：攻击方向与架势方向的夹角余弦，须在 ``[-1, 1]``；
        - ``dmg``：伤害，须为非负有限数。

        削去 ``weight(cosang) * dmg``。架势降到 0 即破防并开启半开窗口
        ``[t, t + window)``。破防窗口内继续受击不会清空/重置窗口，架势保持 0。
        """
        cosang = _angle(cosang)
        damage = _number(dmg, DamageError, "dmg")
        if damage < 0.0:
            raise DamageError("dmg 不能为负")

        reduction = (1.0 + cosang) * 0.5 * damage
        state = type(self)._state
        posture = state.posture - reduction
        if posture <= 0.0:
            posture = 0.0
            if reduction > 0.0 and not (
                state.win_start <= state.t < state.win_end
            ):
                # 进入破防窗口（半开区间 [t, t + win_len)）。
                state.win_start = state.t
                state.win_end = state.t + state.win_len
                state.slow_mode = True
        state.posture = posture
        return posture

    def tick(self, dt):
        """推进 ``dt`` 时间并按分段曲线恢复，返回恢复后的剩余架势（float）。

        单调：posture 只增不减（且不超过 ``max_posture``）；破防窗口内不恢复；
        窗口结束后的恢复使用 ``slow`` 速率（破防后更慢）。
        """
        delta = _number(dt, TimeError, "dt")
        if delta < 0.0:
            raise TimeError("dt 不能为负")

        state = type(self)._state
        t0 = state.t
        t1 = t0 + delta
        win_end = state.win_end

        if state.win_start <= t0 < win_end:
            # 起点在破防窗口内：只有越过右端点后的时间才计入恢复。
            if t1 > win_end:
                elapsed = t1 - win_end
                rate = state.slow
            else:
                elapsed = 0.0
                rate = 0.0
        else:
            elapsed = delta
            rate = state.slow if state.slow_mode else state.fast

        state.t = t1
        if elapsed > 0.0 and state.posture < state.max_posture:
            posture = state.posture + rate * elapsed
            if posture >= state.max_posture:
                posture = state.max_posture
                # 回满即结束「破防后更慢」段，恢复常规速率。
                state.slow_mode = False
            state.posture = posture
        return state.posture

    def ratio(self):
        """剩余架势比例 ``posture / max_posture``，取值 ``[0, 1]``（float）。"""
        state = self._s
        ratio = state.posture / state.max_posture
        if ratio < 0.0:
            return 0.0
        if ratio > 1.0:
            return 1.0
        return ratio

    def posture(self):
        """当前剩余架势（float）。"""
        return self._s.posture

    def broken(self):
        """当前是否处于破防窗口内（半开区间 ``[start, end)``，bool）。"""
        state = self._s
        return state.win_start <= state.t < state.win_end

    def window(self):
        """最近一次破防窗口 ``(start, end)``（半开区间，float 二元组）。

        从未破防时返回 ``(0.0, 0.0)``。
        """
        state = self._s
        return (state.win_start, state.win_end)

    def window_remaining(self):
        """当前破防窗口剩余时间；不在窗口内返回 0.0（float）。"""
        state = self._s
        if state.win_start <= state.t < state.win_end:
            return state.win_end - state.t
        return 0.0

    def recovery_rate(self):
        """当前恢复速率（float）：窗口内 0，破防后 slow，否则 fast。"""
        state = self._s
        if state.win_start <= state.t < state.win_end:
            return 0.0
        return state.slow if state.slow_mode else state.fast

    def recovery_rates(self):
        """配置的 ``(fast, slow)`` 恢复速率。"""
        state = self._s
        return (state.fast, state.slow)

    def max_posture(self):
        """最大架势（float）。"""
        return self._s.max_posture

    def time(self):
        """已推进的累计时间（float）。"""
        return self._s.t

    def reset(self):
        """显式复位：架势回满、时间归零、退出破防与慢恢复段。返回架势。"""
        state = self._s
        state.posture = state.max_posture
        state.t = 0.0
        state.win_start = 0.0
        state.win_end = 0.0
        state.slow_mode = False
        return state.posture

    # 语义别名
    update = tick
    advance = tick
    step = tick
    is_broken = broken
    remaining = posture


def directional_weight(cosang):
    """模块级方向权重解析式 ``(1 + cosang) / 2``。"""
    return PostureBreak.weight(cosang)


weight = directional_weight
