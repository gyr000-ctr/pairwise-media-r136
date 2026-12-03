# recoverystate

## 题面（可直接粘贴）

恢复状态（多资源联动 + 阈值退出 + 中断）。约束：必须同时维护生命、耐力、架势三条资源的恢复，每条资源按各自速率恢复且不越上限（≤1e-9）；任一资源达阈值必须退出恢复状态（可测）；受击必须立刻中断恢复并进入冷却（可测）；同帧多资源达阈值必须按优先级退出（优先级可测）；10 万次更新不超过 400 ms；非法速率与非法阈值可区分报错。 工作目录为仓库内的 recoverystate/。 验收：cd recoverystate && python -m pytest tests -q。 实现只允许使用 Python 标准库。

## 运行方式

```bash
cd recoverystate && python -m pytest tests -q
```

初始 15 failed（实现前）。仅使用 Python 标准库。

## 字段

- 所属领域：游戏、图形与多媒体
- 子方向：游戏开发
- 任务类型：Bugfix
- 语言/框架：Python 3, pytest
- 环境可复现等级：无外部依赖
