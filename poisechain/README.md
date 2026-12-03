# poisechain

## 题面（可直接粘贴）

韧链（连续削韧 + 阶段阈值 + 冷却）。约束：必须按阶段阈值累积削韧并在达阈值时进入下一阶段，阶段数与解析式 ≤1e-12；跨阶段时剩余削韧必须结转（守恒 ≤1e-12）；阶段必须单调不回退且冷却期内不再累积（可测）；阶段期满必须复位到初始（可测）；10 万次更新不超过 400 ms；非法阈值序列与非法冷却可区分报错。 工作目录为仓库内的 poisechain/。 验收：cd poisechain && python -m pytest tests -q。 实现只允许使用 Python 标准库。

## 运行方式

```bash
cd poisechain && python -m pytest tests -q
```

初始 15 failed（实现前）。仅使用 Python 标准库。

## 字段

- 所属领域：游戏、图形与多媒体
- 子方向：游戏开发
- 任务类型：Bugfix
- 语言/框架：Python 3, pytest
- 环境可复现等级：无外部依赖
