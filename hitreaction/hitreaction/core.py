"""hitreaction 核心 API（初始未实现，仅标准库）。"""


class HitReaction:
    def __init__(self, parts, cap):
        """构造"""
        raise NotImplementedError

    def hit(self, part, power):
        """受击"""
        raise NotImplementedError

    def value(self):
        """反应值"""
        raise NotImplementedError
