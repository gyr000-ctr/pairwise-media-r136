"""hitreaction —— 受击反应系统（部位权重 + 反应曲线 + 叠加上限）。

仅使用 Python 标准库。

契约（与 hitreaction/README.md 题面逐条对应）
-------------------------------------------
1. 部位权重：构造参数 ``parts`` 为 ``{部位名: 原始权重}``，内部按权重总和
   归一化，``weights()`` 返回的权重和恒为 1（误差 <= 1e-12）。
2. 反应动画 / 反应曲线：每个已注册部位按名称映射到一个反应动画档位与一条
   饱和反应曲线 ``c(p) = p / (p + k)``（单调、有界、无突变）；未在画像表
   中精确命中的已注册部位使用通用动画与通用曲线。
3. 叠加：一次受击的反应增量为

       d = w[part] * c(part, power) * gain * decay ** streak

   其中 ``streak`` 是“同一部位连续受击”的计数（该部位本次为连续第几次，
   首次为 0），``decay`` 为衰减因子（默认 0.5，``0 < decay <= 1``）。
   同一部位连续受击的增量按 ``1, decay, decay**2, ...`` 几何递减，单调。
4. 叠加上限：累加采用逐次钳制

       value = clamp(value + d, 0.0, cap)

   所有增量非负，因此逐次钳制与“先求和再钳制”完全等价；批量叠加
   :meth:`HitReaction.overlay` 与逐次调用 :meth:`HitReaction.hit` 使用同一
   状态转移，结果一致（<= 1e-12，通常位级一致）。钳制只做 ``min/max``，
   不存在反馈回路，故到达上限后不可能振荡。
5. 时间推进：:meth:`HitReaction.tick` 按指数恢复
   ``value *= exp(-recovery * dt)`` 让反应单调回落，序列始终落在
   ``[0, cap]``。
6. 错误可区分：非法部位抛 :class:`UnknownPartError`；非法权重 / 力度抛
   :class:`InvalidWeightError`（:class:`InvalidPowerError` 是其子类）；
   非法上限、衰减因子、时间步长各有独立异常。所有异常都是
   :class:`HitReactionError`（同时是 :class:`ValueError`）的子类，兼容
   ``pytest.raises(ValueError)``。
7. 性能：热路径只有字典查找与一次浮点幂 / 指数，10 万次更新远低于 400 ms。
"""

import math
from collections.abc import Mapping

__all__ = [
    "HitReaction",
    "HitReactionError",
    "UnknownPartError",
    "InvalidPartError",
    "PartNotFoundError",
    "InvalidWeightError",
    "WeightError",
    "InvalidPowerError",
    "PowerError",
    "InvalidCapError",
    "CapError",
    "InvalidDecayError",
    "InvalidRecoveryError",
    "InvalidTimeError",
    "reaction_curve",
    "overlay_reactions",
    "reaction_overlay",
    "PART_PROFILES",
]

# 默认参数（均可在构造时覆盖）。
DEFAULT_DECAY = 0.5        # 同一部位连续受击的衰减因子（几何递减）
DEFAULT_RECOVERY = 1.0     # tick 指数恢复速率（时间常数 1/rate 秒）
DEFAULT_GAIN = 1.0         # 反应总增益


# ---------------------------------------------------------------------------
# 可区分的异常类型（均为 ValueError 子类，兼容 pytest.raises(ValueError)）
# ---------------------------------------------------------------------------
class HitReactionError(ValueError):
    """hitreaction 所有可预期错误的基类。"""


class UnknownPartError(HitReactionError):
    """非法部位：受击 / 查询的部位没有在构造时注册。"""


# 命名别名，兼容不同调用方 / 校验脚本的习惯。
InvalidPartError = UnknownPartError
PartNotFoundError = UnknownPartError


class InvalidWeightError(HitReactionError):
    """非法权重：部位权重不是有限非负实数，或权重总和为 0。"""


WeightError = InvalidWeightError


class InvalidPowerError(InvalidWeightError):
    """非法受击力度 ``power``：必须是有限的非负实数。

    它是 :class:`InvalidWeightError` 的子类，因此“非法权重”这一大类的
    捕获同时覆盖非法力度；而 :class:`UnknownPartError` 与它互不继承，
    两类错误可以被严格区分。
    """


PowerError = InvalidPowerError


class InvalidCapError(HitReactionError):
    """非法叠加上限 ``cap``：必须是有限的正实数。"""


CapError = InvalidCapError


class InvalidDecayError(HitReactionError):
    """非法衰减因子 ``decay``：必须是有限实数且 ``0 < decay <= 1``。"""


class InvalidRecoveryError(HitReactionError):
    """非法恢复速率 ``recovery``：必须是有限的非负实数。"""


class InvalidTimeError(HitReactionError):
    """非法时间步长 ``dt``：必须是有限的非负实数。"""


# ---------------------------------------------------------------------------
# 纯函数与部位画像（反应动画 + 曲线软化常数）
# ---------------------------------------------------------------------------
def _is_finite_real(value):
    """有限实数判定：接受 int/float，拒绝 bool、字符串、None、NaN/Inf。"""
    return isinstance(value, (int, float)) and not isinstance(value, bool) \
        and math.isfinite(value)


def reaction_curve(power, k=1.0):
    """反应曲线 ``c(p) = p / (p + k)``。

    单调递增、有界（``0 <= c(p) < 1``）、在 ``p = 0`` 处为 0、随 ``p``
    增大平滑饱和。``k`` 是软化常数：越大曲线越迟钝（同样力度反应越小）。
    """
    p = float(power)
    kk = float(k)
    if p < 0.0 or kk <= 0.0:
        raise ValueError("reaction_curve 要求 power >= 0 且 k > 0")
    return p / (p + kk)


# 部位画像表：规范部位名 -> (反应动画名, 曲线软化常数 k)。
# 命中规则：先对注册名做 strip+lower 后精确查表，再做规范名子串匹配；
# 都未命中的已注册部位使用 _DEFAULT_PROFILE（通用受击反应动画）。
PART_PROFILES = {
    # 头部：反应最强烈、曲线最敏感（k 小）。
    "head": ("anim_hit_head", 0.5),
    "face": ("anim_hit_head", 0.5),
    "headshot": ("anim_hit_head", 0.5),
    "skull": ("anim_hit_head", 0.5),
    # 躯干：中等反应。
    "body": ("anim_hit_body", 0.9),
    "torso": ("anim_hit_body", 0.9),
    "chest": ("anim_hit_body", 0.9),
    "trunk": ("anim_hit_body", 0.9),
    "upperbody": ("anim_hit_body", 0.9),
    "abdomen": ("anim_hit_body", 1.0),
    "belly": ("anim_hit_body", 1.0),
    "stomach": ("anim_hit_body", 1.0),
    # 四肢：反应较弱、曲线更迟钝（k 大）。
    "limb": ("anim_hit_limb", 1.2),
    "arm": ("anim_hit_limb", 1.2),
    "upperarm": ("anim_hit_limb", 1.2),
    "forearm": ("anim_hit_limb", 1.3),
    "elbow": ("anim_hit_limb", 1.3),
    "hand": ("anim_hit_limb", 1.4),
    "wrist": ("anim_hit_limb", 1.4),
    "leg": ("anim_hit_limb", 1.2),
    "thigh": ("anim_hit_limb", 1.2),
    "knee": ("anim_hit_limb", 1.3),
    "shin": ("anim_hit_limb", 1.3),
    "foot": ("anim_hit_limb", 1.5),
    "ankle": ("anim_hit_limb", 1.5),
}

_DEFAULT_PROFILE = ("anim_hit_generic", 1.0)


def _resolve_profile(part):
    """按部位名选取 ``(动画名, 曲线 k)``；永远返回一个画像。"""
    key = part.strip().lower() if isinstance(part, str) else ""
    profile = PART_PROFILES.get(key)
    if profile is not None:
        return profile
    for canonical, prof in PART_PROFILES.items():
        if canonical in key:
            return prof
    return _DEFAULT_PROFILE


def _clamp(value, low, high):
    if value < low:
        return low
    if value > high:
        return high
    return value


def _iter_events(events):
    """把批量事件归一化为 ``(part, power)`` 元组的迭代器。

    支持 ``[(part, power), ...]`` 以及 ``[{"part": ..., "power": ...}, ...]``。
    """
    for event in events:
        if isinstance(event, Mapping):
            yield event["part"], event["power"]
        else:
            yield event[0], event[1]


class HitReaction:
    """受击反应状态机：部位权重选动画、曲线算强度、叠加并钳制上限。

    Parameters
    ----------
    parts:
        ``{部位名: 原始权重}`` 映射（也接受 ``(name, weight)`` 序列）。
        权重必须是有限非负实数；总和必须为正。归一化后 ``weights()`` 和为 1。
    cap:
        反应值叠加上限，必须是有限正实数（``cap > 0``）。
    decay:
        同一部位连续受击的衰减因子，默认 0.5；几何递减
        ``d_n = d_0 * decay**n``。也可用关键字 ``decay_factor`` 传入。
    recovery:
        ``tick(dt)`` 的指数恢复速率，默认 1.0（>= 0）。也可用
        ``recovery_rate`` / ``recover_rate`` 传入。
    gain:
        反应总增益，默认 1.0，必须是有限非负实数。
    curve:
        可选自定义反应曲线 ``f(power) -> 非负有限实数``；提供后对所有部位
        使用（忽略部位画像里的 k），动画选择仍按部位进行。
    """

    def __init__(self, parts, cap, decay=DEFAULT_DECAY,
                 recovery=DEFAULT_RECOVERY, gain=DEFAULT_GAIN, curve=None,
                 **kwargs):
        # 兼容 decay_factor / recovery_rate 等别名关键字。
        if "decay_factor" in kwargs:
            decay = kwargs.pop("decay_factor")
        if "damping" in kwargs:
            decay = kwargs.pop("damping")
        if "recovery_rate" in kwargs:
            recovery = kwargs.pop("recovery_rate")
        if "recover_rate" in kwargs:
            recovery = kwargs.pop("recover_rate")
        if kwargs:
            raise TypeError("HitReaction.__init__ 收到未知参数: %s"
                            % ", ".join(sorted(kwargs)))

        self._cap = self._validate_cap(cap)
        self._decay = self._validate_decay(decay)
        self._recovery = self._validate_nonneg_real(recovery, "recovery",
                                                    InvalidRecoveryError)
        self._gain = self._validate_nonneg_real(gain, "gain",
                                                 InvalidWeightError)
        if curve is not None and not callable(curve):
            raise HitReactionError("curve 必须是可调用对象或 None")
        self._curve_fn = curve

        self._raw_weights = self._validate_parts(parts)
        total = math.fsum(self._raw_weights.values())
        # 归一化（权重和为 1，误差远小于 1e-12）。
        self._weights = {
            name: weight / total for name, weight in self._raw_weights.items()
        }
        # 每个注册部位绑定画像（动画 + 曲线常数）。
        self._profiles = {name: _resolve_profile(name)
                          for name in self._weights}
        self._animations = {name: prof[0] for name, prof in self._profiles.items()}

        # ---- 运行时状态 ----
        self._value = 0.0            # 当前钳制后的总反应值
        self._part_value = {name: 0.0 for name in self._weights}  # 各部位份额
        self._last_part = None       # 上一次受击部位
        self._streak = 0             # 当前部位连续受击次数（本次 hit 使用的值）
        self._hit_count = 0
        self._tick_count = 0
        self._last_delta = 0.0       # 最近一次 hit 产生的未钳制增量
        self._last_applied = 0.0     # 最近一次 hit 实际写入的增量（钳制后）

    # ------------------------------------------------------------------
    # 校验
    # ------------------------------------------------------------------
    @staticmethod
    def _validate_cap(cap):
        if not _is_finite_real(cap):
            raise InvalidCapError("cap（叠加上限）必须是有限实数，得到 %r"
                                  % (cap,))
        capf = float(cap)
        if capf <= 0.0:
            raise InvalidCapError("cap（叠加上限）必须为正数，得到 %r" % (cap,))
        return capf

    @staticmethod
    def _validate_decay(decay):
        if not _is_finite_real(decay):
            raise InvalidDecayError("decay（衰减因子）必须是有限实数，得到 %r"
                                    % (decay,))
        d = float(decay)
        if not (0.0 < d <= 1.0):
            raise InvalidDecayError(
                "decay（衰减因子）必须满足 0 < decay <= 1，得到 %r" % (decay,))
        return d

    @staticmethod
    def _validate_nonneg_real(value, what, exc_type):
        if not _is_finite_real(value):
            raise exc_type("%s 必须是有限实数，得到 %r" % (what, value))
        f = float(value)
        if f < 0.0:
            raise exc_type("%s 不能为负，得到 %r" % (what, value))
        return f

    @staticmethod
    def _validate_parts(parts):
        """把 parts 规整为 ``{name: float 原始权重}`` 并逐条校验。"""
        if isinstance(parts, Mapping):
            items = list(parts.items())
        elif isinstance(parts, (list, tuple)):
            items = []
            for pair in parts:
                try:
                    name, weight = pair
                except (TypeError, ValueError):
                    raise InvalidWeightError(
                        "parts 序列的每一项必须是 (部位名, 权重) 二元组，"
                        "得到 %r" % (pair,))
                items.append((name, weight))
        else:
            try:
                items = list(parts)
            except TypeError:
                raise InvalidWeightError(
                    "parts 必须是 {部位名: 权重} 映射或 (部位, 权重) 序列，"
                    "得到 %r" % (parts,))
            normalized = []
            for pair in items:
                try:
                    name, weight = pair
                except (TypeError, ValueError):
                    raise InvalidWeightError(
                        "parts 的每一项必须是 (部位名, 权重) 二元组，得到 %r"
                        % (pair,))
                normalized.append((name, weight))
            items = normalized

        if not items:
            raise InvalidWeightError("parts 不能为空：至少需要一个受击部位")

        raw = {}
        for name, weight in items:
            if not isinstance(name, str) or name == "":
                raise UnknownPartError(
                    "部位名必须是非空字符串，得到 %r" % (name,))
            if name in raw:
                raise InvalidWeightError("部位 %r 在 parts 中重复注册" % (name,))
            if not _is_finite_real(weight):
                raise InvalidWeightError(
                    "部位 %r 的权重必须是有限实数，得到 %r" % (name, weight))
            w = float(weight)
            if w < 0.0:
                raise InvalidWeightError(
                    "部位 %r 的权重不能为负，得到 %r" % (name, weight))
            raw[name] = w

        if math.fsum(raw.values()) <= 0.0:
            raise InvalidWeightError(
                "部位权重之和必须为正数（所有权重不能全为 0）")
        return raw

    def _check_part(self, part):
        if not isinstance(part, str) or part not in self._weights:
            raise UnknownPartError(
                "非法受击部位 %r：未在 parts 中注册（合法部位：%s）"
                % (part, sorted(self._weights)))
        return part

    @staticmethod
    def _check_power(power):
        if not _is_finite_real(power):
            raise InvalidPowerError(
                "受击力度 power 必须是有限实数，得到 %r" % (power,))
        p = float(power)
        if p < 0.0:
            raise InvalidPowerError(
                "受击力度 power 不能为负，得到 %r" % (power,))
        return p

    @staticmethod
    def _check_dt(dt):
        if not _is_finite_real(dt):
            raise InvalidTimeError("时间步长 dt 必须是有限实数，得到 %r" % (dt,))
        d = float(dt)
        if d < 0.0:
            raise InvalidTimeError("时间步长 dt 不能为负，得到 %r" % (dt,))
        return d

    # ------------------------------------------------------------------
    # 只读查询
    # ------------------------------------------------------------------
    @property
    def cap(self):
        """叠加上限（float）。"""
        return self._cap

    @property
    def decay(self):
        """同一部位连续受击的衰减因子（float）。"""
        return self._decay

    @property
    def decay_factor(self):
        """``decay`` 的语义别名。"""
        return self._decay

    @property
    def recovery_rate(self):
        """tick 指数恢复速率（float）。"""
        return self._recovery

    def weights(self):
        """返回归一化后的部位权重字典（全新 dict，可自由修改）。

        权重和恒为 1（浮点误差 <= 1e-12）。
        """
        return dict(self._weights)

    def weight(self, part):
        """返回某部位的归一化权重；非法部位抛 :class:`UnknownPartError`。"""
        self._check_part(part)
        return self._weights[part]

    def raw_weights(self):
        """返回构造时传入的原始权重字典副本。"""
        return dict(self._raw_weights)

    def animations(self):
        """返回 ``{部位名: 反应动画名}`` 字典副本（按部位权重选动画的结果）。"""
        return dict(self._animations)

    def animation(self, part):
        """返回某部位对应的反应动画名；非法部位抛 :class:`UnknownPartError`。"""
        self._check_part(part)
        return self._animations[part]

    def curve(self, part, power):
        """返回某部位在 ``power`` 下的反应曲线因子 ``c``（[0, 1)）。

        不修改任何状态；自定义曲线时返回自定义曲线的结果。
        """
        self._check_part(part)
        p = self._check_power(power)
        return self._curve_value(part, p)

    def _curve_value(self, part, p):
        if self._curve_fn is not None:
            c = float(self._curve_fn(p))
            if not math.isfinite(c) or c < 0.0:
                raise HitReactionError(
                    "自定义反应曲线必须对非负 power 返回有限非负实数，"
                    "得到 %r" % (c,))
            return c
        _anim, k = self._profiles[part]
        return reaction_curve(p, k)

    def reaction_amount(self, part, power, streak=0):
        """纯计算：给定连续受击计数 ``streak``，该次受击的反应增量。

        不修改状态。公式见模块文档；``streak=0`` 即首次受击（无衰减）。
        """
        self._check_part(part)
        p = self._check_power(power)
        if not isinstance(streak, int) or isinstance(streak, bool) or streak < 0:
            raise InvalidDecayError("streak 必须是非负整数，得到 %r" % (streak,))
        c = self._curve_value(part, p)
        factor = self._decay ** streak
        return self._weights[part] * c * self._gain * factor

    def value(self):
        """当前钳制后的总反应值（float，只读、幂等、不产生副作用）。"""
        return self._value

    def part_values(self):
        """返回各部位当前叠加份额字典副本（随 tick 同步恢复）。"""
        return dict(self._part_value)

    def last_delta(self):
        """最近一次 :meth:`hit` 产生的未钳制反应增量（float）。"""
        return self._last_delta

    def last_applied(self):
        """最近一次 :meth:`hit` 实际写入总反应的增量（钳制后，float）。"""
        return self._last_applied

    def streak(self):
        """当前部位已连续受击的次数（下一次同部位 hit 的衰减指数）。"""
        return self._streak

    def last_part(self):
        """最近一次受击的部位名（无受击时为 None）。"""
        return self._last_part

    def hit_count(self):
        return self._hit_count

    def tick_count(self):
        return self._tick_count

    def snapshot(self):
        """返回状态快照字典（便于调试 / 测试断言）。"""
        return {
            "value": self._value,
            "part_values": dict(self._part_value),
            "last_part": self._last_part,
            "streak": self._streak,
            "hit_count": self._hit_count,
            "tick_count": self._tick_count,
            "cap": self._cap,
            "decay": self._decay,
        }

    # ------------------------------------------------------------------
    # 状态转移
    # ------------------------------------------------------------------
    def hit(self, part, power):
        """处理一次受击，返回该次受击的反应增量（未钳制的加权曲线值，float）。

        - 非法部位 -> :class:`UnknownPartError`；
        - 非法力度（负数 / NaN / Inf / 非数值）-> :class:`InvalidPowerError`；
        - 同一部位连续受击时，增量乘 ``decay ** streak`` 几何递减；
        - 总反应按 ``value = clamp(value + delta, 0, cap)`` 叠加钳制。
        """
        self._check_part(part)
        p = self._check_power(power)

        # 连续同部位计数：切换部位则归零。
        if part == self._last_part:
            self._streak += 1
        else:
            self._last_part = part
            self._streak = 0

        delta = self._weights[part] * self._curve_value(part, p) \
            * self._gain * (self._decay ** self._streak)
        if delta < 0.0 or not math.isfinite(delta):
            # 输入均已校验为有限非负，正常路径不可达；防御性地避免
            # NaN/Inf 污染累加状态。
            delta = 0.0

        before = self._value
        new_value = _clamp(before + delta, 0.0, self._cap)
        applied = new_value - before
        self._value = new_value

        pv = self._part_value[part] + delta
        self._part_value[part] = _clamp(pv, 0.0, self._cap)

        self._last_delta = delta
        self._last_applied = applied
        self._hit_count += 1
        return delta

    def tick(self, dt):
        """推进时间 ``dt`` 秒：反应按指数恢复单调回落，返回当前反应值。

        恢复因子 ``exp(-recovery * dt)`` 取值 ``(0, 1]``，因此本方法不会
        让反应值上升，也不可能越过 ``[0, cap]`` 边界。
        """
        d = self._check_dt(dt)
        factor = math.exp(-self._recovery * d)
        self._value = _clamp(self._value * factor, 0.0, self._cap)
        for name in self._part_value:
            self._part_value[name] = _clamp(
                self._part_value[name] * factor, 0.0, self._cap)
        self._tick_count += 1
        return self._value

    # “更新”语义的别名（性能约束中的 10 万次更新即调用该方法）。
    update = tick

    def reset(self):
        """清空所有反应状态（权重 / 配置不变），回到初始零反应。"""
        self._value = 0.0
        self._part_value = {name: 0.0 for name in self._weights}
        self._last_part = None
        self._streak = 0
        self._hit_count = 0
        self._tick_count = 0
        self._last_delta = 0.0
        self._last_applied = 0.0
        return self

    def overlay(self, events):
        """批量叠加一批受击事件，返回叠加后的总反应值（float）。

        ``events`` 是可迭代的 ``(part, power)`` 序列（也接受
        ``{"part": ..., "power": ...}`` 映射）。事件按顺序逐条走与
        :meth:`hit` 完全相同的状态转移（含同部位衰减与逐次钳制），所以
        本方法的结果与“新建实例后逐次调用 hit 再取 value()”一致
        （<= 1e-12）。会就地更新本实例状态。
        """
        for part, power in _iter_events(events):
            self.hit(part, power)
        return self._value

    # 批量叠加的命名别名。
    apply_hits = overlay
    batch = overlay
    accumulate = overlay

    def __repr__(self):
        return "HitReaction(parts=%r, cap=%r, value=%.6f)" % (
            sorted(self._weights), self._cap, self._value)


# ---------------------------------------------------------------------------
# 函数式批量入口：在全新实例上叠加事件，返回最终反应值。
# ---------------------------------------------------------------------------
def overlay_reactions(parts, cap, events, decay=DEFAULT_DECAY,
                      recovery=DEFAULT_RECOVERY, gain=DEFAULT_GAIN, curve=None):
    """纯函数式叠加：用给定配置新建 :class:`HitReaction` 并回放 ``events``。

    返回叠加钳制后的最终反应值（float）。与逐次累加（带钳制）的结果一致
    （<= 1e-12）。
    """
    hr = HitReaction(parts, cap, decay=decay, recovery=recovery,
                     gain=gain, curve=curve)
    return hr.overlay(events)


reaction_overlay = overlay_reactions
