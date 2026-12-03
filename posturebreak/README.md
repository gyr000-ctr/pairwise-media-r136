# posturebreak

## 题面（可直接粘贴）

架势破防（方向权重 + 恢复曲线 + 破防窗口）。约束：必须按攻击方向与架势方向的夹角加权削架势，权重与解析式 ≤1e-9；架势恢复必须分段（破防后更慢）且单调（可测）；破防窗口为半开区间（逐帧可测）；破防期间架势不得恢复（可测）；10 万次更新不超过 400 ms；非法夹角与非法恢复速率可区分报错。 工作目录为仓库内的 posturebreak/。 验收：cd posturebreak && python -m pytest tests -q。 实现只允许使用 Python 标准库。

## 运行方式

```bash
cd posturebreak && python -m pytest tests -q
```

初始 15 failed（实现前）。仅使用 Python 标准库。

## 字段

- 所属领域：游戏、图形与多媒体
- 子方向：游戏开发
- 任务类型：Bugfix
- 语言/框架：Python 3, pytest
- 环境可复现等级：无外部依赖
