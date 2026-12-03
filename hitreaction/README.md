# hitreaction

## 题面（可直接粘贴）

受击反应（部位权重 + 反应曲线 + 叠加上限）。约束：必须按受击部位权重选取反应动画并叠加，叠加结果与逐次累加（带钳制）一致（≤1e-12）；叠加必须钳制到上限且不得振荡（可测）；部位权重和为 1（≤1e-12）；同一部位连续受击必须按衰减因子递减（单调，可测）；10 万次更新不超过 400 ms；非法部位与非法权重可区分报错。 工作目录为仓库内的 hitreaction/。 验收：cd hitreaction && python -m pytest tests -q。 实现只允许使用 Python 标准库。

## 运行方式

```bash
cd hitreaction && python -m pytest tests -q
```

初始 15 failed（实现前）。仅使用 Python 标准库。

## 字段

- 所属领域：游戏、图形与多媒体
- 子方向：游戏开发
- 任务类型：Bugfix
- 语言/框架：Python 3, pytest
- 环境可复现等级：无外部依赖
