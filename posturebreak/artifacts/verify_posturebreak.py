"""独立差分验证：posturebreak 实现 vs 朴素参考模型。

运行：python3 artifacts/verify_posturebreak.py
仅标准库。逐帧比对剩余架势、比例、破防状态与窗口端点。
"""

import math
import os
import random
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import posturebreak  # noqa: E402

EPS = 1e-9


class Ref:
    """朴素参考：每步用很小的时间片直接积分，窗口用绝对时间判断。"""

    def __init__(self, mp, fast, slow, window=None):
        self.mp = float(mp)
        self.fast = float(fast)
        self.slow = float(slow)
        self.wlen = self.mp / self.fast if window is None else float(window)
        self.posture = self.mp
        self.t = 0.0
        self.ws = 0.0
        self.we = 0.0
        self.slow_mode = False

    def hit(self, cosang, dmg):
        red = (1.0 + cosang) * 0.5 * dmg
        self.posture = max(0.0, self.posture - red)
        if red > 0.0 and self.posture <= 0.0 and not (self.ws <= self.t < self.we):
            self.ws = self.t
            self.we = self.t + self.wlen
            self.slow_mode = True

    def tick(self, dt):
        r = 1000  # 细分为小片，靠误差累积检验单调与端点语义
        sub = dt / r
        for _ in range(r):
            t0 = self.t
            t1 = t0 + sub
            if self.ws <= t0 < self.we:
                frac = max(0.0, t1 - self.we)
                rate = self.slow
            else:
                frac = sub
                rate = self.slow if self.slow_mode else self.fast
            self.posture = min(self.mp, self.posture + rate * frac)
            if self.posture >= self.mp:
                self.slow_mode = False
            self.t = t1
        return self.posture


def main():
    random.seed(1234)
    fails = 0
    for case in range(200):
        mp = random.uniform(20, 200)
        fast = random.uniform(1, 20)
        slow = random.uniform(0.2, fast)
        window = random.choice([None, random.uniform(0.5, mp / fast)])
        impl = posturebreak.PostureBreak(mp, fast, slow, window)
        impl.reset()
        ref = Ref(mp, fast, slow, window)
        for step in range(400):
            if random.random() < 0.55:
                cosang = random.choice([-1.0, -0.5, 0.0, 0.5, 1.0, random.uniform(-1, 1)])
                dmg = random.uniform(0, 3 * mp)
                impl.hit(cosang, dmg)
                ref.hit(cosang, dmg)
            else:
                dt = random.uniform(0, 3)
                impl.tick(dt)
                ref.tick(dt)
            if abs(impl.posture() - ref.posture) > 1e-6:
                fails += 1
                print("posture mismatch", case, step, impl.posture(), ref.posture)
                break
            if abs(impl.ratio() - ref.posture / mp) > EPS:
                fails += 1
                print("ratio mismatch", case, step)
                break
            if impl.broken() != (ref.ws <= ref.t < ref.we):
                fails += 1
                print("broken mismatch", case, step, impl.broken(), ref.ws, ref.t, ref.we)
                break
            if abs(impl.window()[0] - ref.ws) > EPS or abs(impl.window()[1] - ref.we) > EPS:
                fails += 1
                print("window mismatch", case, step)
                break
    print("differential cases:", "OK" if fails == 0 else "%d FAIL" % fails)

    # 单调性 + 不越上限
    p = posturebreak.PostureBreak(100.0, 10.0, 2.0)
    p.reset()
    last = p.posture()
    bad = 0
    for _ in range(5000):
        if random.random() < 0.4:
            p.hit(random.uniform(-1, 1), random.uniform(0, 200))
            last = p.posture()
            if not (0.0 - EPS <= last <= 100.0 + EPS):
                bad += 1
        else:
            p.tick(random.uniform(0, 1))
            cur = p.posture()
            if cur < last - EPS or cur > 100.0 + EPS:
                bad += 1
            last = cur
    print("tick monotonic + clamped:", "OK" if bad == 0 else "%d FAIL" % bad)

    # 性能
    p = posturebreak.PostureBreak(100.0, 10.0, 2.0)
    p.reset()
    t0 = time.perf_counter()
    for i in range(100_000):
        p.hit(0.5, 1.0) if i & 1 else p.tick(0.01)
    print("100k updates: %.2f ms" % ((time.perf_counter() - t0) * 1000.0))

    return 1 if fails or bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
