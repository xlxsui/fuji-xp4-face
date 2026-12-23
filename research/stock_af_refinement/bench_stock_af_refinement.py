# -*- coding: utf-8 -*-
"""Stock AF Pipeline Refinement V1 bench (自包含, 零依赖)。

合成候选流自带生成: 运动真脸 (分数围绕门槛波动, 弱光段下沉)
+ 随机假候选; 每遍 60 段 x 40 帧。主口径每组 3 个种子三遍
平均 (42-44 为头条组, 另 5 组换种子复测); drive 假驱动统计
种子 42-59 全程; 专项场景: 骤停 / 反转 / 静止 / 框宽 / 弱分。
指标: 误差 mae_px (越低越好)、抖动 jitter_px (越低越好)、
召回 recall (越高越好)、假输出率 false_rate (越低越好)、
假驱动 (drive=True 但输出未命中真脸的帧数, 越低越好)。
命中判据: 输出与真脸中心曼哈顿距离 <= 脸宽。
合成只验形态与相对增益, 证据 E1 封顶, 未真机。

运行: python3 bench_stock_af_refinement.py
署名: irves3h。
"""
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from stock_baseline import STOCK, StockPipeline
from stock_af_refinement import RefinementPipeline, V1


def run(seed, make_pipe, seqs=60, frames=40):
    """主口径一遍: 返回四指标 dict。make_pipe() -> 新管线实例。"""
    rng = random.Random(seed + 23000)
    err = jit = n = hit = false_out = total = 0
    for _ in range(seqs):
        w = rng.choice((80, 100, 120))
        x = rng.randrange(60, 200)
        y = rng.randrange(80, 260)
        vx = rng.choice((3, 5, 7, -4))
        vy = rng.choice((0, 1, -1))
        pipe = make_pipe()
        prev = None
        for f in range(frames):
            x += vx
            y += vy
            if x < 40 or x > 600:
                vx = -vx
                x += 2 * vx
            total += 1
            cands = []
            # 真候选: 分数围绕门槛波动 (弱光段 15-24 帧更低)
            base = 150 if 15 <= f < 25 else 210
            score = base + rng.randrange(-70, 71)
            cands.append((x + rng.randrange(-4, 5),
                          y + rng.randrange(-4, 5), w, score))
            for _ in range(rng.choice((0, 0, 1, 1, 2))):
                cands.append((rng.randrange(0, 640), rng.randrange(0, 480),
                              rng.choice((60, 90, 120)),
                              rng.randrange(90, 241)))
            out = pipe.step(cands)
            if out is None:
                prev = None
                continue
            d = abs(out[0] - x) + abs(out[1] - y)
            if d <= w:  # 命中真脸
                hit += 1
                err += d
                n += 1
                if prev is not None:
                    jit += (abs(out[0] - prev[0] - vx)
                            + abs(out[1] - prev[1] - vy))
                prev = out
            else:
                false_out += 1
                prev = None
    return {"mae_px": round(err / n, 3) if n else 999,
            "jitter_px": round(jit / n, 3) if n else 999,
            "recall": round(hit / total, 4),
            "false_rate": round(false_out / total, 4)}


def avg(make_pipe, seeds=(42, 43, 44)):
    """一组种子三遍平均 (每测三次口径)。"""
    rs = [run(s, make_pipe) for s in seeds]
    return {k: round(sum(r[k] for r in rs) / len(rs), 4) for k in rs[0]}


def drive_run(seed, cfg):
    """同主口径候选流, 统计假驱动 / 驱动输出总数。"""
    rng = random.Random(seed + 23000)
    fd = td = 0
    for _ in range(60):
        w = rng.choice((80, 100, 120))
        x = rng.randrange(60, 200)
        y = rng.randrange(80, 260)
        vx = rng.choice((3, 5, 7, -4))
        vy = rng.choice((0, 1, -1))
        pipe = RefinementPipeline(cfg)
        for f in range(40):
            x += vx
            y += vy
            if x < 40 or x > 600:
                vx = -vx
                x += 2 * vx
            cands = []
            base = 150 if 15 <= f < 25 else 210
            cands.append((x + rng.randrange(-4, 5), y + rng.randrange(-4, 5),
                          w, base + rng.randrange(-70, 71)))
            for _ in range(rng.choice((0, 0, 1, 1, 2))):
                cands.append((rng.randrange(0, 640), rng.randrange(0, 480),
                              rng.choice((60, 90, 120)),
                              rng.randrange(90, 241)))
            out = pipe.step(cands)
            if out is None:
                continue
            if pipe.drive:
                td += 1
                if abs(out[0] - x) + abs(out[1] - y) > w:
                    fd += 1
    return fd, td


def stop_scenario(cfg, seeds=range(200)):
    """匀速 6px/帧 20 帧后骤停: 过冲峰值/回稳帧数/停后 MAE。"""
    peaks, settles, post = [], [], []
    for s in seeds:
        rng = random.Random(9000 + s)
        pipe = RefinementPipeline(cfg)
        x = 200
        outs = []
        for f in range(40):
            if f < 20:
                x += 6
            outs.append(pipe.step([(x + rng.randrange(-4, 5),
                                    240 + rng.randrange(-4, 5), 100, 220)]))
        peaks.append(max(o[0] - x for o in outs[20:]))
        post.append(sum(abs(o[0] - x) + abs(o[1] - 240)
                        for o in outs[20:36]) / 16)
        st = 20
        for f in range(20, 40):
            if all(abs(o[0] - x) <= 2 for o in outs[f:f + 3]):
                st = f - 20
                break
        settles.append(st)
    n = len(peaks)
    return (round(sum(peaks) / n, 3), round(sum(settles) / n, 3),
            round(sum(post) / n, 3))


def reversal_scenario(cfg, seeds=range(200)):
    """匀速 6px/帧 20 帧后瞬时反向: 反转后 12 帧 MAE/超前峰值。"""
    maes, peaks = [], []
    for s in seeds:
        rng = random.Random(11000 + s)
        pipe = RefinementPipeline(cfg)
        x = 200
        outs, xs = [], []
        for f in range(40):
            x += 6 if f < 20 else -6
            xs.append(x)
            outs.append(pipe.step([(x + rng.randrange(-4, 5),
                                    240 + rng.randrange(-4, 5), 100, 220)]))
        maes.append(sum(abs(outs[f][0] - xs[f]) + abs(outs[f][1] - 240)
                        for f in range(20, 32)) / 12)
        peaks.append(max(outs[f][0] - xs[f] for f in range(20, 32)))
    n = len(maes)
    return round(sum(maes) / n, 3), round(sum(peaks) / n, 3)


def static_scenario(cfg, seeds=range(200)):
    """静止真脸+候选噪声: 稳态 MAE/逐帧抖动 (曼哈顿)。"""
    maes, jits = [], []
    for s in seeds:
        rng = random.Random(3000 + s)
        pipe = RefinementPipeline(cfg)
        prev = None
        e = j = n = 0
        for f in range(40):
            out = pipe.step([(320 + rng.randrange(-4, 5),
                              240 + rng.randrange(-4, 5), 100, 220)])
            if f >= 10:
                e += abs(out[0] - 320) + abs(out[1] - 240)
                n += 1
                if prev is not None:
                    j += abs(out[0] - prev[0]) + abs(out[1] - prev[1])
            prev = out
        maes.append(e / n)
        jits.append(j / (n - 1))
    n = len(maes)
    return round(sum(maes) / n, 3), round(sum(jits) / n, 3)


def width_scenarios(cfg, seeds=range(200)):
    """框宽: 阶跃 wMAE (80->120)/噪声框宽抖动/漂移 wMAE (每帧+1)。"""
    step_err = noise_jit = drift = 0.0
    seeds = list(seeds)
    for s in seeds:
        rng = random.Random(7000 + s)
        pipe = RefinementPipeline(cfg)
        outs = []
        for f in range(40):
            w = 80 if f < 20 else 120
            outs.append(pipe.step([(320 + rng.randrange(-4, 5),
                                    240 + rng.randrange(-4, 5), w, 220)]))
        step_err += sum(abs(o[2] - 120) for o in outs[20:36]) / 16
        rng = random.Random(8000 + s)
        pipe = RefinementPipeline(cfg)
        prev = None
        j = 0
        for f in range(40):
            o = pipe.step([(320 + rng.randrange(-4, 5),
                            240 + rng.randrange(-4, 5),
                            100 + rng.randrange(-10, 11), 220)])
            if prev is not None and f >= 10:
                j += abs(o[2] - prev)
            prev = o[2]
        noise_jit += j / 30
        rng = random.Random(9000 + s)
        pipe = RefinementPipeline(cfg)
        err = 0
        for f in range(40):
            w = 80 + f
            o = pipe.step([(320 + rng.randrange(-4, 5),
                            240 + rng.randrange(-4, 5), w, 220)])
            if f >= 10:
                err += abs(o[2] - w)
        drift += err / 30
    n = len(seeds)
    return (round(step_err / n, 3), round(noise_jit / n, 3),
            round(drift / n, 3))


def weak_scenario(cfg, score=125, falselock=False, frames=60,
                  seeds=range(100)):
    """弱分冷启动: 召回/首捕获帧。falselock=首帧远处高分假候选。"""
    hits = tot = 0
    firsts = []
    for s in seeds:
        rng = random.Random((2000 if falselock else 1000) + s)
        pipe = RefinementPipeline(cfg)
        x = 100
        first = None
        for f in range(frames):
            x += 3
            tot += 1
            cands = [(x + rng.randrange(-2, 3), 225 + rng.randrange(-2, 3),
                      120, score + rng.randrange(-5, 6))]
            if falselock and f == 0:
                cands.append((520, 180, 90, 200))
            out = pipe.step(cands)
            if out is not None and abs(out[0] - x) + abs(out[1] - 225) <= 120:
                hits += 1
                if first is None:
                    first = f
        firsts.append(first if first is not None else frames)
    return round(hits / tot, 4), round(sum(firsts) / len(firsts), 2)


if __name__ == "__main__":
    print("== 主口径: V0 原厂形态基线 vs V1 (每组三遍平均) ==")
    for seeds in ((42, 43, 44), (45, 46, 47), (48, 49, 50),
                  (51, 52, 53), (54, 55, 56), (57, 58, 59)):
        print("V0", seeds, avg(lambda: StockPipeline(STOCK), seeds))
        print("V1", seeds, avg(lambda: RefinementPipeline(V1), seeds))
    rs = [drive_run(s, V1) for s in range(42, 60)]
    print("V1 drive 种子42-59 假驱动", sum(r[0] for r in rs),
          "/ 驱动输出", sum(r[1] for r in rs))
    print("== 专项场景 (V1) ==")
    print("骤停 峰值/回稳帧/停后MAE", stop_scenario(V1))
    print("反转 MAE12/超前峰值", reversal_scenario(V1))
    print("静止 MAE/抖动", static_scenario(V1))
    print("框宽 阶跃/噪声抖/漂移", width_scenarios(V1))
    for score in (125, 132):
        print("弱分%d冷启动 召回/首捕获帧" % score,
              weak_scenario(V1, score))
    print("弱分125+首帧假锁 召回/首捕获帧", weak_scenario(V1, 125, True))
    print("== 误差-抖动交换前沿 (种子42-44三遍平均, 供真机裁决) ==")
    for name, cfg in [
            ("显示关+链600", V1.replace(disp_gain=1000, chain_w1=600)),
            ("显示关+链700", V1.replace(disp_gain=1000, chain_w1=700)),
            ("显示关+链900", V1.replace(disp_gain=1000, chain_w1=900)),
            ("V1采纳", V1),
            ("disp_adapt4500", V1.replace(disp_adapt_milli=4500)),
            ("disp_adapt6000", V1.replace(disp_adapt_milli=6000)),
            ("tie向旧prev505+lead1625",
             V1.replace(disp_gain=1000, prev_milli=505, lead_milli=1625))]:
        print("前沿", name, avg(lambda c=cfg: RefinementPipeline(c)))
