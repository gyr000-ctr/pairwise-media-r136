"""posturebreak 核心 API（初始未实现，仅标准库）。"""


class PostureBreak:
    def __init__(self, max_posture, fast, slow):
        """构造"""
        raise NotImplementedError

    def hit(self, cosang, dmg):
        """削架势"""
        raise NotImplementedError

    def tick(self, dt):
        """恢复"""
        raise NotImplementedError
