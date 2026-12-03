"""recoverystate 核心 API（初始未实现，仅标准库）。"""


class RecoveryState:
    def __init__(self, rates, thresholds):
        """构造"""
        raise NotImplementedError

    def tick(self, dt):
        """推进"""
        raise NotImplementedError

    def hit(self):
        """受击中断"""
        raise NotImplementedError
