# -*- coding: utf-8 -*-
"""Stock AF Pipeline Refinement V1 自测 (自包含, 零依赖)。

覆盖: 静止收敛无系统偏差 / 首帧只显示不驱动 / 弱分 tentative
建立与不一致拒绝 / 弱分 far 一致接管 / far 连续性 / 驱动
innovation 门 / 反向机动 / 滑行带前导不驱动 / score_adjust 与
cost_fn 扩展钩子 / 机型参数表 / 显示 alpha-beta 压抖 /
骤停显示回稳 / V0 基线形态 sanity / 确定性。
运行: python3 test_stock_af_refinement.py
署名: irves3h。
"""
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from stock_baseline import STOCK, StockPipeline
from stock_af_refinement import BODY_PROFILES, RefinementPipeline, V1


def check(name, cond):
    if not cond:
        raise AssertionError(name)
    print("PASS", name)


# 静止收敛无系统偏差 (tie 向新观测后半像素偏差消除)
p = RefinementPipeline()
out = None
for _ in range(30):
    out = p.step([(320, 240, 100, 220)])
check("静止收敛", out == (320, 240, 100))
check("drive第2帧起", p.drive is True and p.coasting is False)

# 首帧不驱动
p = RefinementPipeline()
p.step([(320, 240, 100, 220)])
check("首帧只显示不驱动", p.drive is False)

# 弱分 tentative: 首帧不显示, 两帧一致确认建立, 确认帧不驱动
p = RefinementPipeline()
out = p.step([(200, 240, 120, 125)])
check("弱分首帧tentative不显示", out is None and p.drive is False)
out = p.step([(203, 240, 120, 125)])
check("弱分两帧一致确认", out is not None and abs(out[0] - 203) <= 2
      and p.drive is False)
out = p.step([(206, 240, 120, 125)])
check("弱分确认后驱动", out is not None and p.drive is True)
# 弱分不一致不确认
p = RefinementPipeline()
p.step([(200, 240, 120, 125)])
out = p.step([(400, 400, 120, 125)])
check("弱分不一致不确认", out is None)
# 过低分不 tentative
p = RefinementPipeline()
p.step([(200, 240, 120, 100)])
out = p.step([(203, 240, 120, 100)])
check("低于tent_score不建立", out is None)

# 弱真脸+首帧假锁: far 弱分一致接管
p = RefinementPipeline()
p.step([(520, 180, 90, 200), (103, 225, 120, 125)])   # 假锁
p.step([(106, 225, 120, 125)])                        # far 弱第1帧
out = p.step([(109, 225, 120, 125)])                  # 一致接管
check("弱分far一致接管", out is not None and abs(out[0] - 109) <= 3)

# far 连续性: 远处高分假候选不带偏真脸 far 历史
p = RefinementPipeline()
p.step([(510, 242, 120, 215)])                        # 假锁
p.step([(205, 253, 120, 200)])                        # far 真第1帧
out = p.step([(212, 254, 120, 200), (100, 100, 120, 240)])
check("far连续性不被高分假带偏",
      out is not None and abs(out[0] - 212) <= 3)

# 驱动 innovation 门: 假锁后随机假候选接力不驱动
p = RefinementPipeline()
p.step([(510, 242, 120, 215), (200, 259, 120, 145)])
out = p.step([(498, 287, 120, 223), (205, 253, 120, 234)])
check("假锁接力不驱动", out is not None and p.drive is False)

# 反向机动: 速度快速转向
p = RefinementPipeline()
x = 200
for f in range(15):
    x += 6
    p.step([(x, 240, 100, 220)])
vel_before = p.vel[0]
for f in range(6):
    x -= 6
    p.step([(x, 240, 100, 220)])
check("反向vel快速转向", vel_before > 0 and p.vel[0] < 0)

# 滑行带前导且不驱动
p = RefinementPipeline()
x = 200
for f in range(15):
    x += 6
    p.step([(x, 240, 100, 220)])
out = p.step([])
check("滑行带前导且不驱动",
      out is None or (p.coasting and p.drive is False
                      and out[0] > p.prev_out[0]))

# score_adjust / cost_fn 钩子 (含弱分冷启动路径只调整一次)
p = RefinementPipeline(score_adjust=lambda cands: [100] * len(cands))
check("score_adjust小模型插口",
      p.step([(320, 240, 100, 50)]) == (320, 240, 100))
p = RefinementPipeline(cost_fn=lambda c, pred, ref, cfg: 0)
p.step([(320, 240, 100, 220)])
check("cost_fn可替换", p.step([(330, 240, 100, 220),
                               (310, 240, 100, 220)]) is not None)

# 机型参数表 (含跨机型待核参考位与显示层关停对照)
for name in ("GFX100_XP4_V1", "GFX100_XP4_显示层关停对照",
             "GFX100S_XP4_待核", "X-T4_XP4_待核", "X-S10_XP4_待核"):
    p = RefinementPipeline(BODY_PROFILES[name])
    assert p.step([(320, 240, 100, 220)]) == (320, 240, 100), name
check("机型profile含待核参考位", True)


# 显示层: 交替噪声下显示步进小于显示关闭版
def disp_jitter(cfg):
    rng = random.Random(5)
    p = RefinementPipeline(cfg)
    prev = None
    j = 0
    for f in range(60):
        out = p.step([(320 + rng.randrange(-4, 5),
                       240 + rng.randrange(-4, 5), 100, 220)])
        if prev is not None and f >= 15:
            j += abs(out[0] - prev[0]) + abs(out[1] - prev[1])
        prev = out
    return j


check("显示alpha-beta压抖", disp_jitter(V1)
      < disp_jitter(V1.replace(disp_gain=1000)))

# 骤停后显示不长期拖尾: 停后 15 帧内回到真值 2px 内
p = RefinementPipeline()
x = 200
out = None
for f in range(20):
    x += 6
    out = p.step([(x, 240, 100, 220)])
for f in range(15):
    out = p.step([(x, 240, 100, 220)])
check("骤停显示回稳", abs(out[0] - x) <= 2 and abs(out[1] - 240) <= 2)

# V0 基线形态: 静止收敛、运动滞后方向正确 (输出在真脸后方)
p = StockPipeline(STOCK)
out = None
for _ in range(30):
    out = p.step([(320, 240, 100, 220)])
check("V0静止收敛", out == (320, 240, 100))
p = StockPipeline(STOCK)
x = 100
for _ in range(30):
    x += 5
    out = p.step([(x, 240, 100, 220)])
check("V0运动滞后", out is not None and x - out[0] >= 10)

# 确定性: 同候选流两遍逐帧相同
def run_stream():
    rng = random.Random(99)
    p = RefinementPipeline(V1)
    x = 150
    outs = []
    for f in range(500):
        x += rng.choice((3, 5, -4))
        cands = [(x + rng.randrange(-4, 5), 240 + rng.randrange(-4, 5),
                  100, 220),
                 (rng.randrange(640), rng.randrange(480), 90,
                  rng.randrange(90, 241))]
        outs.append((p.step(cands), p.drive, p.coasting))
    return outs


check("确定性500帧逐帧相同", run_stream() == run_stream())
print("PASS 20")
