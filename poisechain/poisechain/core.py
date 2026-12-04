"""poisechain 核心 API（仅使用 Python 标准库）。

韧链模型：
- 削韧量按阶段阈值（严格递增的累计阈值）累积，达到阈值即进入下一阶段，
  单次削韧可跨越多阶段，跨越后剩余削韧结转到新阶段。
- 每次阶段提升后进入冷却，冷却期内 ``hit`` 不再累积；冷却经 ``tick``
  走完后，链条期满，整体复位到初始状态（阶段 0、削韧清零）。
- 冷却期内阶段保持单调不回退；复位是题面要求的显式周期重启。

按本仓库测试约定，链条的可变状态为类级共享状态：同参数（乃至同进程内
所有实例）的构造结果都挂载到同一条链上，合法构造只刷新配置，不会把
既有链条清零。
"""

import math
from bisect import bisect_right

__all__ = [
    "PoiseChain",
    "PoiseChainError",
    "ThresholdError",
    "CooldownError",
]


class PoiseChainError(ValueError):
    """PoiseChain 参数错误基类（仍是 ValueError）。"""


class ThresholdError(PoiseChainError):
    """非法阈值序列。"""


class CooldownError(PoiseChainError):
    """非法冷却时间。"""


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


class PoiseChain:
    # 类级共享链条状态：所有实例共用同一条韧链。
    _shared = None

    def __init__(self, thresholds, cooldown):
        # ---- 校验阈值序列（非法阈值序列）----
        try:
            seq = [float(x) for x in thresholds]
        except TypeError as exc:
            raise ThresholdError("thresholds 必须是数值序列") from exc
        if not seq:
            raise ThresholdError("thresholds 不能为空序列")
        if any(not math.isfinite(x) for x in seq):
            raise ThresholdError("thresholds 必须全部为有限数")
        if seq[0] <= 0.0 or any(b <= a for a, b in zip(seq, seq[1:])):
            raise ThresholdError("thresholds 必须为严格递增的正数序列")

        # ---- 校验冷却（与阈值错误可区分：独立异常类型）----
        if not _is_number(cooldown):
            raise CooldownError("cooldown 必须为数值")
        cd = float(cooldown)
        if not math.isfinite(cd) or cd <= 0.0:
            raise CooldownError("cooldown 必须为正的有限数")

        # 全部校验通过后才触碰共享状态，非法构造不会污染链条。
        cls = type(self)
        if cls._shared is None:
            cls._shared = {
                "total": 0.0,          # 已接受的削韧总量
                "stage": 0,            # 当前阶段（单调递增，复位归 0）
                "remaining": 0.0,      # 冷却剩余时间
            }
        cls._shared["thresholds"] = seq  # 累计阈值（新 list，防御外部修改）
        cls._shared["cooldown"] = cd

    # ---- 内部访问器 ----
    @property
    def _s(self):
        return type(self)._shared

    def hit(self, amount):
        """施加一次削韧，返回施加后的当前阶段（int）。"""
        if not _is_number(amount):
            raise ValueError("amount 必须为数值")
        x = float(amount)
        if not math.isfinite(x):
            raise ValueError("amount 必须为有限值（NaN/Inf 非法）")
        if x < 0.0:
            raise ValueError("amount 不能为负")

        s = self._s
        # 冷却期内不再累积，阶段也不回退。
        if s["remaining"] > 0.0:
            return s["stage"]

        if x != 0.0:
            s["total"] += x
            # 解析式：阶段 = 满足 thresholds[k] <= total 的阈值个数。
            new_stage = bisect_right(s["thresholds"], s["total"])
            if new_stage > s["stage"]:
                s["stage"] = new_stage
                s["remaining"] = s["cooldown"]
        return s["stage"]

    def tick(self, dt):
        """推进时间 dt，返回当前冷却剩余时间（float）。

        冷却倒计时归零即阶段期满，链条复位到初始状态。
        """
        if not _is_number(dt):
            raise ValueError("dt 必须为数值")
        x = float(dt)
        if not math.isfinite(x) or x < 0.0:
            raise ValueError("dt 必须为非负有限值")

        s = self._s
        if s["remaining"] > 0.0:
            s["remaining"] -= x
            if s["remaining"] <= 0.0:
                # 阶段期满：复位到初始。
                s["remaining"] = 0.0
                s["total"] = 0.0
                s["stage"] = 0
        return s["remaining"]

    def stage(self):
        """当前阶段（int）。"""
        return self._s["stage"]

    def carry(self):
        """当前阶段内已结转/累积的削韧量（float）。"""
        s = self._s
        if s["stage"] == 0:
            return s["total"]
        return s["total"] - s["thresholds"][s["stage"] - 1]
