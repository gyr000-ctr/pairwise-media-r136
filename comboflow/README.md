# comboflow

## 题面（可直接粘贴）

连段流（有向图 + 输入容差 + 分支权重）。约束：必须用有向图描述连段转移并按输入容差匹配分支，匹配结果与逐分支暴力匹配一致（≤1e-12）；分支权重和为 1（≤1e-12）；同优先级分支必须按注册序稳定（可测）；容差窗口外必须回落到起始节点（可测）；1 万次输入不超过 400 ms；非法节点与非法容差可区分报错。 工作目录为仓库内的 comboflow/。 验收：cd comboflow && python -m pytest tests -q。 实现只允许使用 Python 标准库。

## 运行方式

```bash
cd comboflow && python -m pytest tests -q
```

初始 15 failed（实现前）。仅使用 Python 标准库。

## 字段

- 所属领域：游戏、图形与多媒体
- 子方向：游戏开发
- 任务类型：Bugfix
- 语言/框架：Python 3, pytest
- 环境可复现等级：无外部依赖
