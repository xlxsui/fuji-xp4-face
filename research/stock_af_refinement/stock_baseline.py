# -*- coding: utf-8 -*-
"""V0 原厂形态基线 (stock-form baseline)。

按静态分析得到的原厂管线形态参数化复刻, 作为 Refinement V1 的
同口径对照基线: 硬件候选报告 (B 门槛) -> 10 子块历史链 ->
几何关联 (最近者) -> 链等权平均 -> 中心平滑混合输出;
眼 B 值分档 (139/124/108/93) 靠约 5 帧迟滞建立。
已知数值 (链长 10、迟滞约 5 帧、B 分档、A150/B170) 证据 E2;
关联门 (600‰ 脸宽) 与平滑混合比 (50%) 静态面未定点,
标 assumed 基线, 真机差分后须复核 (见测试清单)。
该形态的测量特征: 输出滞后约 5.5 帧量级 (10 帧等权链平均
约 4.5 帧 + 平滑约 1 帧), 抖动低是滞后的副产品。

纯整数, 零依赖。合成口径对照用, 不是固件代码的逐字复刻。
署名: irves3h。
"""
__all__ = ["StockConfig", "StockPipeline", "STOCK"]


class StockConfig:
    __slots__ = ("chain_len", "recent_weight", "assoc_gate_permille",
                 "score_rel_gate_permille", "hysteresis_frames",
                 "smooth_mix_percent", "b_face", "b_eye_tiers")
    def __init__(self, chain_len=10, recent_weight=0,
                 assoc_gate_permille=600, score_rel_gate_permille=0,
                 hysteresis_frames=5, smooth_mix_percent=50,
                 b_face=170, b_eye_tiers=(139, 124, 108, 93)):
        for k in self.__slots__:
            setattr(self, k, locals()[k])
    def replace(self, **kw):
        d = {k: getattr(self, k) for k in self.__slots__}
        d.update(kw); return StockConfig(**d)


STOCK = StockConfig()  # V0 原厂形态; assoc/smooth 为 assumed 基线


class StockPipeline:
    """候选流 -> 历史链 -> 关联 -> 链平均 -> 平滑混合输出。
    cand: list of (cx, cy, w, score)；返回 (cx, cy, w) 或 None。"""
    def __init__(self, cfg=None):
        self.cfg = cfg or STOCK
        self.chain = []          # 最近关联观测（新->旧）
        self.prev_out = None
        self.consec = 0          # 连续检出计数（迟滞建立）
        self.tier = 0
    def b_effective(self):
        # 脸轮 B=170；迟滞建立后眼轮分档放宽（原厂形态）
        if self.consec >= self.cfg.hysteresis_frames:
            return self.cfg.b_eye_tiers[min(self.tier, 3)]
        return self.cfg.b_face
    def step(self, cands):
        cfg = self.cfg
        b = self.b_effective()
        pool = [c for c in cands if c[3] >= b]  # 硬件门槛报告
        if cfg.score_rel_gate_permille and pool:
            mx = max(c[3] for c in pool)
            pool = [c for c in pool
                    if c[3] * 1000 >= mx * cfg.score_rel_gate_permille]
        ref = self.prev_out or (self.chain[0] if self.chain else None)
        chosen = None
        if pool:
            if ref is None:
                chosen = max(pool, key=lambda c: c[3])
            else:
                gate = max(20, ref[2] * cfg.assoc_gate_permille // 1000)
                near = [c for c in pool
                        if abs(c[0] - ref[0]) + abs(c[1] - ref[1]) <= gate]
                if near:  # 几何关联：最近者（原厂形态）
                    chosen = min(near, key=lambda c:
                                 abs(c[0] - ref[0]) + abs(c[1] - ref[1]))
        if chosen is None:
            self.consec = 0
            return None
        self.consec += 1
        if self.consec >= cfg.hysteresis_frames and self.tier < 3:
            self.tier += 1
        self.chain.insert(0, chosen)
        del self.chain[cfg.chain_len:]
        # 链平均: 等权 (V0) 或近帧加权
        if cfg.recent_weight:
            ws = [cfg.recent_weight ** i for i in range(len(self.chain))]
            # recent_weight<1 用千分比整数权重
            ws = [max(1, int(1000 * (cfg.recent_weight / 1000) ** i))
                  for i in range(len(self.chain))]
        else:
            ws = [1] * len(self.chain)
        tot = sum(ws)
        out = tuple(sum(c[i] * w for c, w in zip(self.chain, ws)) // tot
                    for i in range(3))
        if self.prev_out is not None:
            m = cfg.smooth_mix_percent
            out = tuple((out[i] * m + self.prev_out[i] * (100 - m)) // 100
                        for i in range(3))
        self.prev_out = out
        return out
