"""comboflow 核心 API：连段流（有向图 + 输入容差 + 分支权重），仅标准库。

模型：
- 连段流是一张有向图：节点表示连段状态，边表示一次输入转移。
- feed(name, t) 表示在时刻 t 输入了名为 name 的动作：
  从当前节点出发，查找目标节点名为 name 的出边，
  且 |t - 上一次成功转移时刻| 不超过容差（首次输入无窗口限制）。
- 多个候选分支按权重降序选择，权重相同（同优先级）时按注册序稳定取先。
- 没有匹配分支（含容差窗口外）时回落到起始节点。
- 每个节点的分支权重归一化后和为 1：显式边权重不足 1 时，
  剩余部分视为回落到起始节点的隐式分支。
"""

import math

__all__ = [
    "ComboFlow",
    "ComboFlowError",
    "NodeError",
    "ToleranceError",
    "WeightError",
]


class ComboFlowError(ValueError):
    """comboflow 非法参数错误基类（ValueError 子类）。"""


class NodeError(ComboFlowError):
    """非法节点：空节点名、未注册节点等。"""


class ToleranceError(ComboFlowError):
    """非法容差或非法时间输入（非有限数、非正容差等）。"""


class WeightError(ComboFlowError):
    """非法分支权重（非有限数、非正数）。"""


def _check_name(name):
    if not isinstance(name, str) or not name:
        raise NodeError("非法节点名: %r" % (name,))
    return name


def _check_input(name):
    # feed 的输入是单键动作：必须是长度为 1 的字符串
    if not isinstance(name, str) or len(name) != 1:
        raise NodeError("非法输入名: %r" % (name,))
    return name


def _check_time(t):
    if isinstance(t, bool) or not isinstance(t, (int, float)):
        raise ToleranceError("非法时间输入: %r" % (t,))
    t = float(t)
    if not math.isfinite(t):
        raise ToleranceError("非法时间输入: %r" % (t,))
    return t


class _Edge(object):
    __slots__ = ("src", "dst", "weight", "order")

    def __init__(self, src, dst, weight, order):
        self.src = src
        self.dst = dst
        self.weight = weight
        self.order = order  # 注册序，用于同优先级稳定选择


class ComboFlow(object):
    def __init__(self, tolerance):
        """构造：tolerance 为输入容差，必须是有限正数。"""
        if isinstance(tolerance, bool) or not isinstance(tolerance, (int, float)):
            raise ToleranceError("非法容差: %r" % (tolerance,))
        tolerance = float(tolerance)
        if not math.isfinite(tolerance) or tolerance <= 0.0:
            raise ToleranceError("非法容差: %r" % (tolerance,))
        self._tol = tolerance
        self._nodes = {}   # name -> 是否入口节点
        self._edges = []   # 全部边，注册序
        self._out = {}     # src -> [出边...]，注册序
        self._start = None
        self._current = None
        self._has_entry = False
        self._last_t = None  # 上一次成功转移的时刻

    # ---- 图构建 ----

    def node(self, name, entry=False):
        """加节点；entry 为真时标记为起始节点。已存在返回 False，否则 True。"""
        _check_name(name)
        if name in self._nodes:
            return False
        self._nodes[name] = bool(entry)
        if self._current is None:
            self._current = name
        if self._start is None:
            self._start = name
        if entry and not self._has_entry:
            self._has_entry = True
            self._start = name
            self._current = name
        return True

    def edge(self, src, dst, weight=1.0):
        """加有向边 src -> dst，weight 为分支权重（有限正数）。"""
        _check_name(src)
        _check_name(dst)
        if isinstance(weight, bool) or not isinstance(weight, (int, float)):
            raise WeightError("非法分支权重: %r" % (weight,))
        weight = float(weight)
        if not math.isfinite(weight) or weight <= 0.0:
            raise WeightError("非法分支权重: %r" % (weight,))
        e = _Edge(src, dst, weight, len(self._edges))
        self._edges.append(e)
        self._out.setdefault(src, []).append(e)
        return True

    # ---- 查询 ----

    def tolerance(self):
        """返回输入容差（float）。"""
        return float(self._tol)

    def current(self):
        """返回当前节点名；图为空时返回空串。"""
        return self._current if self._current is not None else ""

    def weights(self, name):
        """返回 name 节点的归一化分支权重列表（和为 1）。

        显式边权重之和不足 1 时，末尾追加回落起始节点的隐式分支权重；
        超过 1 时按比例归一化；无出边时只有隐式回落分支 [1.0]。
        """
        _check_name(name)
        outs = self._out.get(name, ())
        total = 0.0
        for e in outs:
            total += e.weight
        if not outs:
            return [1.0]
        if total >= 1.0:
            return [e.weight / total for e in outs]
        return [e.weight for e in outs] + [1.0 - total]

    # ---- 匹配 ----

    def _within(self, t):
        return self._last_t is None or abs(t - self._last_t) <= self._tol

    @staticmethod
    def _pick(candidates):
        # 权重降序；同权重按注册序稳定（candidates 已按注册序给出，
        # 严格大于才替换，故先注册者优先）。
        best = None
        for e in candidates:
            if best is None or e.weight > best.weight:
                best = e
        return best

    def _select(self, src, name, t):
        """按目标名索引的匹配（feed 使用）。"""
        if not self._within(t):
            return None
        return self._pick([e for e in self._out.get(src, ()) if e.dst == name])

    def match(self, name, t):
        """从当前节点匹配分支，返回选中的边或 None（不修改状态）。"""
        _check_input(name)
        t = _check_time(t)
        if self._current is None:
            return None
        return self._select(self._current, name, t)

    def brute_match(self, name, t):
        """逐分支暴力匹配（扫描全部边），结果与 match 一致。"""
        _check_input(name)
        t = _check_time(t)
        if self._current is None or not self._within(t):
            return None
        src = self._current
        return self._pick([e for e in self._edges
                           if e.src == src and e.dst == name])

    # ---- 输入 ----

    def feed(self, name, t):
        """输入：在时刻 t 输入动作 name，返回转移后的当前节点名。

        name 必须是单字符输入名；无匹配分支（含容差窗口外）时回落到起始节点。
        """
        _check_input(name)
        t = _check_time(t)
        if self._current is None:
            return ""
        e = self._select(self._current, name, t)
        if e is None:
            # 容差窗口外或无匹配分支：回落起始节点
            self._current = self._start
            self._last_t = None
            return self._current
        self._current = e.dst
        self._last_t = t
        return self._current
