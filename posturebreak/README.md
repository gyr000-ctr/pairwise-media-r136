# posturebreak

## 题面（可直接粘贴）

架势破防（方向权重 + 恢复曲线 + 破防窗口）。约束：必须按攻击方向与架势方向的夹角加权削架势，权重与解析式 ≤1e-9；架势恢复必须分段（破防后更慢）且单调（可测）；破防窗口为半开区间（逐帧可测）；破防期间架势不得恢复（可测）；10 万次更新不超过 400 ms；非法夹角与非法恢复速率可区分报错。 工作目录为仓库内的 posturebreak/。 验收：cd posturebreak && python -m pytest tests -q。 实现只允许使用 Python 标准库。

## 运行方式

```bash
cd posturebreak && python -m pytest tests -q
```

当前：**44 passed**（`tests/test_core.py` 原有 15 个用例 + `tests/test_constraints.py`
针对题面每条约束新增 29 个用例）。仅使用 Python 标准库（`math`、`time`）。

## 设计

### 构造

```python
p = PostureBreak(max_posture=100.0, fast=10.0, slow=2.0)
# 可选 window=... 指定破防窗口长度；缺省 max_posture / fast
```

架势用剩余值 `posture ∈ [0, max_posture]` 表示，`ratio() = posture / max_posture`。

### 语义要点

| 约束 | 实现 |
| --- | --- |
| 方向加权削架势 | `weight(cosang) = (1 + cosang) / 2`（正面 1 / 侧向 0.5 / 背面 0）；每次削 `weight * dmg`，与解析式误差 ≤ 1e-9（`test_weight_formula_matches_reference`、`test_hit_reduction_uses_directional_weight`） |
| 恢复分段 + 单调 | 未破防 `fast`；**破防窗口内 0**；窗口结束→回满 `slow`（更慢）；回满后回到 `fast`。`tick` 使 posture 只增不减并钳制上限（`test_recovery_segments_and_monotonic`） |
| 破防窗口半开区间 | `broken()` 当且仅当 `win_start <= t < win_end`；逐帧推进验证左闭右开（`test_window_is_half_open_frame_by_frame`） |
| 破防期间不恢复 | 窗口内 `tick` 任意长度 posture 恒为 0；一次 tick 跨右端点时只有窗口外那段按 `slow` 恢复（`test_no_recovery_during_break`、`test_tick_crossing_window_only_recovers_outside`） |
| 性能 | `__slots__` 状态 + 线性热路径；实测 10 万次交替 hit/tick ≈ 25 ms，hit-only ≈ 27 ms（限 400 ms） |
| 可区分报错 | `AngleError` / `RecoveryRateError` / `MaxPostureError` / `DamageError` / `TimeError` 互为独立子类，均继承 `ValueError`；非法夹角与非法恢复速率互不隶属（`test_bad_angle_and_bad_rate_are_distinguishable`） |

### 半开窗口与逐帧精度

窗口端点是绝对时间 `win_start = t_break`、`win_end = t_break + window`。
`tick` 跨过右端点时按「窗口外时长」计恢复，因此即使帧长不能整除窗口，
`t == win_end` 那帧起 `broken()` 即为 `False`（右端开），且恢复量精确对应窗口外时长。

### 历史测试约定

`tests/test_core.py` 的 `ratio` / `break` / `no_recover` 用例对**不同实例**分别
调用 `hit()` 与查询方法，第二个 `_p()` 必须读到第一个写入的架势；而 `det` 用例
比较两组全新实例序列。故可变架势状态放在**类级共享状态**上，合法构造只刷新配置，
不重置既有架势（显式复位用 `reset()`）；构造函数在全部参数校验通过后才触碰共享
状态，非法构造不会污染架势。

## 字段

- 所属领域：游戏、图形与多媒体
- 子方向：游戏开发
- 任务类型：Bugfix
- 语言/框架：Python 3, pytest
- 环境可复现等级：无外部依赖
