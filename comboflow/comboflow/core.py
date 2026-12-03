"""comboflow 核心 API（初始未实现，仅标准库）。"""


class ComboFlow:
    def __init__(self, tolerance):
        """构造"""
        raise NotImplementedError

    def node(self, name, entry):
        """加节点"""
        raise NotImplementedError

    def feed(self, name, t):
        """输入"""
        raise NotImplementedError
