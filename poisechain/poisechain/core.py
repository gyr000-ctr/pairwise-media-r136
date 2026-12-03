"""poisechain 核心 API（初始未实现，仅标准库）。"""


class PoiseChain:
    def __init__(self, thresholds, cooldown):
        """构造"""
        raise NotImplementedError

    def hit(self, amount):
        """削韧"""
        raise NotImplementedError

    def stage(self):
        """当前阶段"""
        raise NotImplementedError
