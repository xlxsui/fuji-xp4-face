# -*- coding: utf-8 -*-
"""Stock AF Pipeline Refinement V1 —— 原厂形态 AF 管线的参数与机制细化。

谱系: V0 = 原厂形态基线 (stock-form baseline, 见 stock_baseline.py);
本模块 = V1, 为内部迭代 V2.3 -> V3.9 共 17 步的累计成果
(逐版记录见 docs/STOCK_AF_REFINEMENT_RESEARCH.md)。

管线形态与原厂一致: 候选门控 -> 几何关联 -> 历史链加权平均 ->
中心平滑 -> 输出。细化只发生在原厂已有环节内, 外加三层分离:
显示/驱动分离 (drive 标记)、估计/检测分离 (双斜率速度估计)、
显示/关联分离 (显示层 alpha-beta)。主要机制:
1. 历史链 10 帧等权 -> 3 帧加权 (1000/500/160) + prev 平滑
   tie 向新观测 (prev_milli=495), 输出滞后由约 5.5 帧量级
   降到约 1.5 帧量级, 再以输出前导补偿 (lead) 补残余滞后;
   前导只推返回值、不写回关联参考, 软门 + 渐入保静止与早期帧。
2. 关联代价 = 距离(对 3 帧速度预测点) - 分数奖励 + 尺寸差惩罚,
   双脸交叉时不换人; 档位门 (tiers) 下移 + 弱分 tentative
   两帧一致性建立, 弱光真候选不被门控挡在门外。
3. 遮挡滑行 <=3 帧 (速度 EMA 外推、带前导、只显示不驱动);
   长 miss 重置 + 远处一致性接管, 假锁/换人后可恢复。
4. 驱动确认高于显示: 新轨首帧、滑行帧、innovation 不一致帧
   drive=False, 只显示不驱动合焦。
5. 显示层创新自适应 alpha-beta (disp_gain=375,
   disp_adapt_milli=3750): 显示位置维护亚像素状态 + 速度前馈,
   按增益 k 吸收与核心输出的创新, k 随创新幅度自适应
   (小创新多平滑、大创新快跟随); 速度塌陷/反号、新轨、滑行时
   显示直接同步核心输出。注意: 返回值是显示框; 真机 AF 驱动点
   应取核心+前导, 显示滤波不进驱动回路, 上机时须拆分
   (见 docs/STOCK_AF_REFINEMENT_V1.md 局限节)。
6. 双斜率速度估计 (slope_len=7 估计 / detect_len=5 检测):
   估计噪声与骤停/反转检测延迟分离。

接口: step(cands) -> (cx, cy, w) | None, cands 为
(cx, cy, w, score) 列表; .drive / .coasting 标记同返。
扩展点: score_adjust 小模型插口 (候选入口调整分数)、
cost_fn 关联代价替换、六环节方法
_gate_threshold/_select/_coast/_smooth/_lead/_display 可单环替换、
参数集中 RefinementConfig、BODY_PROFILES 机型参数表
(跨机型参考位数值未核, 标待核, 不得直接当该机型标定值)。

纯整数 (显示状态为 milli-px 定点), 零依赖。合成样本标定,
证据 E1 封顶, 未真机; 参数须真机 A/B/A 重标。
主攻 GFX100 (X-Processor 4), 逻辑留其他同代机型参考。
署名: irves3h。
"""
__all__ = ["RefinementConfig", "RefinementPipeline", "V1", "BODY_PROFILES"]


def _tdiv(a, b):
    q = abs(a) // b
    return q if a >= 0 else -q


def _rdiv(a, b):
    q = (abs(a) + b // 2) // b
    return q if a >= 0 else -q


class RefinementConfig:
    """全部可调参数集中于此;分组注释即环节边界。
    机型相关(换机型须重标): tiers/b_face/far_score(分数尺度)、
    assoc_gate/far_pair_max/drive_*_max(坐标尺度/帧率)、
    lead_*/reversal_gate(帧率/滞后)。通用逻辑不绑数值。"""
    __slots__ = (
        # 门控环节
        "tiers", "tier_every", "b_face", "miss_reset",
        "far_streak", "far_score", "far_pair_max", "far_second_max",
        "tent_score", "tent_pair", "far_cont_max",
        # 关联环节
        "assoc_gate", "score_bonus", "size_penalty", "pred_frames",
        # 滑行环节
        "coast_frames", "coast_guard",
        # 平滑环节
        "chain_w1", "chain_w2", "prev_milli", "width_deadband",
        "manoeuvre_prev", "manoeuvre_frames",
        # 前导补偿环节
        "lead_milli", "lead_cap", "lead_gate_lo", "lead_gate_hi",
        "vel_div_cap", "stop_ratio", "stop_min", "lead_ramp",
        "reversal_gate",
        # 驱动确认环节
        "drive_jump_max", "drive_innov_max", "stop_decay_slow_vel",
        # 速度估计环节(双斜率)
        "slope_len", "detect_len",
        # 显示环节(alpha-beta)
        "disp_gain", "disp_adapt_milli", "disp_snap_vel",
    )

    def __init__(self, tiers=(127, 112, 96, 75), tier_every=2, b_face=140,
                 miss_reset=7, far_streak=4, far_score=140,
                 far_pair_max=18, far_second_max=20,
                 tent_score=110, tent_pair=20, far_cont_max=32,
                 assoc_gate=700, score_bonus=60, size_penalty=600,
                 pred_frames=3000, coast_frames=3, coast_guard=2,
                 chain_w1=500, chain_w2=160, prev_milli=495,
                 width_deadband=2, manoeuvre_prev=375,
                 manoeuvre_frames=5,
                 lead_milli=1425, lead_cap=10, lead_gate_lo=256,
                 lead_gate_hi=448, vel_div_cap=8, stop_ratio=60,
                 stop_min=128, lead_ramp=(300, 600, 800, 900, 950),
                 reversal_gate=768,
                 drive_jump_max=20, drive_innov_max=28,
                 stop_decay_slow_vel=640,
                 slope_len=7, detect_len=5,
                 disp_gain=375, disp_adapt_milli=3750,
                 disp_snap_vel=512):
        for k in self.__slots__:
            setattr(self, k, locals()[k])

    def replace(self, **kw):
        d = {k: getattr(self, k) for k in self.__slots__}
        d.update(kw)
        return RefinementConfig(**d)


V1 = RefinementConfig()
# 机型参数表: 新机型在此加一行 profile,管线代码不动。
# 跨机型参考位: XP4 同代机型逻辑可直接参考, 但分数尺度/
# 坐标尺度/帧率数值未核, 暂以 GFX100 值占位并标待核,
# 上机前必须按该机型候选流重标 tiers/b_face/far_score 与
# 像素类门限, 不得直接当该机型标定值使用。
BODY_PROFILES = {
    "GFX100_XP4_V1": V1,
    # 显示层关停对照: 双斜率以 slope_len=5/detect_len=0 关停,
    # 显示层以 disp_gain=1000 关停(输出与核心+前导逐字相同),
    # reversal_gate 回 640; 其余机制与 V1 相同。
    "GFX100_XP4_显示层关停对照": RefinementConfig(
        reversal_gate=640, slope_len=5, detect_len=0,
        disp_gain=1000, disp_adapt_milli=0, disp_snap_vel=0),
    "GFX100S_XP4_待核": V1,   # 待核: 分数尺度/坐标尺度/帧率
    "X-T4_XP4_待核": V1,      # 待核: 同上, 且传感器/读出不同
    "X-S10_XP4_待核": V1,     # 待核: 同上
}


class RefinementPipeline:
    """候选 (cx,cy,w,score) 列表 -> (cx,cy,w) 或 None。
    drive=False 表示只显示不驱动合焦(新轨首帧/滑行帧/
    innovation不一致帧)。
    score_adjust: None 或 callable(cands)->list[int] 分数调整(小模型插口)。
    cost_fn: None 或 callable(cand,pred,ref,cfg)->int 关联代价(越小越好)。
    """
    __slots__ = ("cfg", "score_adjust", "cost_fn", "c0", "c1", "c2", "n",
                 "prev_out", "consec", "tier", "miss", "coasting", "far_n",
                 "vel", "vel_n", "hist", "consec_chosen", "prev_chosen",
                 "drive", "last_lead", "far_hist", "man", "tent",
                 "disp", "disp_prev_vel")

    def __init__(self, cfg=None, score_adjust=None, cost_fn=None):
        self.cfg = cfg or V1
        self.score_adjust = score_adjust
        self.cost_fn = cost_fn
        self.c0 = self.c1 = self.c2 = None
        self.n = 0
        self.prev_out = None
        self.consec = 0
        self.tier = 0
        self.miss = 0
        self.coasting = False
        self.far_n = 0
        self.vel = [0, 0]
        self.vel_n = 0
        self.hist = []
        self.consec_chosen = 0
        self.prev_chosen = False
        self.drive = False
        self.last_lead = (0, 0)
        self.far_hist = []
        self.tent = None
        self.man = 0
        self.disp = None
        self.disp_prev_vel = [0, 0]

    def _reset(self):
        self.tier = 0
        self.consec = 0
        self.miss = 0
        self.far_n = 0
        self.coasting = False
        self.c0 = self.c1 = self.c2 = None
        self.n = 0
        self.prev_out = None
        self.last_lead = (0, 0)
        self.far_hist = []
        self.tent = None
        self.disp = None
        self.disp_prev_vel = [0, 0]

    # ---- 环节1: 门控阈值 ----
    def _gate_threshold(self):
        if self.consec >= 1:
            return self.cfg.tiers[min(self.tier, 3)]
        return self.cfg.b_face

    # ---- 环节2: 关联选择(含远处接管计数) ----
    def _select(self, cands, b):
        cfg = self.cfg
        ref = self.prev_out if self.prev_out is not None else self.c0
        if ref is None:  # 首帧: 过门最高分
            chosen, best = None, -1
            for c in cands:
                if c[3] >= b and c[3] > best:
                    best, chosen = c[3], c
            return chosen, None
        gate = max(20, ref[2] * cfg.assoc_gate // 1000)
        rx, ry, rw = ref[0], ref[1], ref[2]
        if self.c2 is not None:
            px = rx + (self.c0[0] - self.c2[0]) * cfg.pred_frames // 2000
            py = ry + (self.c0[1] - self.c2[1]) * cfg.pred_frames // 2000
        elif self.c1 is not None:
            px = rx + (self.c0[0] - self.c1[0]) * cfg.pred_frames // 1000
            py = ry + (self.c0[1] - self.c1[1]) * cfg.pred_frames // 1000
        else:
            px, py = rx, ry
        chosen, far_cands, best = None, [], None
        far_min = min(cfg.far_score, cfg.tent_score)
        for c in cands:
            d = abs(c[0] - rx) + abs(c[1] - ry)
            if d > gate and c[3] >= far_min:
                far_cands.append(c)
            if c[3] < b or d > gate:
                continue
            if self.cost_fn is not None:
                cost = self.cost_fn(c, (px, py), ref, cfg)
            else:
                cost = (abs(c[0] - px) + abs(c[1] - py)
                        - c[3] * cfg.score_bonus // 1000
                        + abs(c[2] - rw) * cfg.size_penalty // 1000)
            if best is None or cost < best:
                best, chosen = cost, c
        far_best = None
        if far_cands:
            # 连续性优先: 已有 far 历史时取与预测位置连续者,
            # 防远处高分假候选带偏一致性历史; 否则取最高分
            # (弱分远候选只在无高分者时作 tentative 历史)。
            if cfg.far_cont_max and self.far_hist:
                lx, ly = self.far_hist[-1]
                if len(self.far_hist) >= 2:
                    lx += self.far_hist[-1][0] - self.far_hist[-2][0]
                    ly += self.far_hist[-1][1] - self.far_hist[-2][1]
                near = min(far_cands,
                           key=lambda c: abs(c[0] - lx) + abs(c[1] - ly))
                if abs(near[0] - lx) + abs(near[1] - ly) \
                        <= cfg.far_cont_max:
                    far_best = near
            if far_best is None:
                hi = [c for c in far_cands if c[3] >= cfg.far_score]
                far_best = max(hi or far_cands, key=lambda c: c[3])
        return chosen, far_best

    def _far_coherent(self):
        """远候选位置一致性: 真脸近似匀速, 随机假候选互不相关。"""
        cfg, h = self.cfg, self.far_hist
        if cfg.far_pair_max and len(h) >= 2 and \
                abs(h[-1][0] - h[-2][0]) \
                + abs(h[-1][1] - h[-2][1]) <= cfg.far_pair_max:
            return True
        if cfg.far_second_max and len(h) >= 3:
            p0, p1, p2 = h[-3], h[-2], h[-1]
            return (abs(p2[0] - 2 * p1[0] + p0[0])
                    + abs(p2[1] - 2 * p1[1] + p0[1])
                    <= cfg.far_second_max)
        return False

    # ---- 环节3: 滑行外推(速度EMA) ----
    def _coast(self):
        cfg = self.cfg
        if not (cfg.coast_frames and self.tier >= cfg.coast_guard
                and self.prev_out is not None
                and self.miss <= cfg.coast_frames and self.n >= 2):
            return None
        vx = max(-12, min(12, _rdiv(self.vel[0], 256)))
        vy = max(-12, min(12, _rdiv(self.vel[1], 256)))
        if self.c2 is not None:
            dw = (self.c0[2] - self.c2[2]) // 2
        else:
            dw = self.c0[2] - self.c1[2]
        dw = max(-8, min(8, dw))
        out = (self.prev_out[0] + vx, self.prev_out[1] + vy,
               max(20, self.prev_out[2] + dw))
        self.prev_out = out
        self.coasting = True
        # 滑行显示带最后一帧前导量(核心位置本身滞后约1.5帧);
        # prev_out 仍存核心位置,关联/后续平滑不受影响。
        return (out[0] + self.last_lead[0], out[1] + self.last_lead[1],
                out[2])

    # ---- 环节4: 平滑(链加权+prev混入,四舍五入;机动放松;框宽死区) ----
    def _smooth(self, chosen):
        cfg = self.cfg
        self.c2, self.c1, self.c0 = self.c1, self.c0, chosen
        if self.n < 3:
            self.n += 1
        w1, w2 = cfg.chain_w1, cfg.chain_w2
        if self.n == 3:
            tot = 1000 + w1 + w2
            out = tuple(_rdiv(self.c0[i] * 1000 + self.c1[i] * w1
                              + self.c2[i] * w2, tot) for i in range(3))
        elif self.n == 2:
            tot = 1000 + w1
            out = tuple(_rdiv(self.c0[i] * 1000 + self.c1[i] * w1, tot)
                        for i in range(3))
        else:
            out = (self.c0[0], self.c0[1], self.c0[2])
        if self.prev_out is not None:
            p = self.prev_out
            pm = cfg.manoeuvre_prev if self.man > 0 else cfg.prev_milli
            if self.man > 0:
                self.man -= 1
            ow = p[2] if abs(out[2] - p[2]) <= cfg.width_deadband \
                else out[2]
            out = (_rdiv(out[0] * (1000 - pm) + p[0] * pm, 1000),
                   _rdiv(out[1] * (1000 - pm) + p[1] * pm, 1000),
                   ow)
        self.prev_out = out
        return out

    def _step_core(self, cands):
        cfg = self.cfg
        if self.score_adjust is not None:  # 小模型插口: 只调整分数
            adj = self.score_adjust(cands)
            cands = [(c[0], c[1], c[2], c[3] + a)
                     for c, a in zip(cands, adj)]
        if self.prev_out is None and self.c0 is None:
            # 冷启动: 高分候选直接建立; 弱分候选先 tentative
            # 暂存不显示, 两帧位置一致才确认 (一致性证据
            # 替代分数证据, 确认后直接 tier2)。
            hi = [c for c in cands if c[3] >= cfg.b_face]
            if hi:
                self.tent = None
                chosen = max(hi, key=lambda c: c[3])
            else:
                low = [c for c in cands if c[3] >= cfg.tent_score]
                if not low:
                    self.tent = None
                    return None
                chosen = None
                if self.tent is not None:
                    near = [c for c in low
                            if abs(c[0] - self.tent[0])
                            + abs(c[1] - self.tent[1]) <= cfg.tent_pair]
                    if near:
                        chosen = min(
                            near,
                            key=lambda c: abs(c[0] - self.tent[0])
                            + abs(c[1] - self.tent[1]))
                        self.tent = None
                        self.tier = 2
                if chosen is None:
                    self.tent = max(low, key=lambda c: c[3])
                    return None
            self.miss = 0
            self.coasting = False
            self.consec += 1
            if self.tier < 3 and self.consec % cfg.tier_every == 0:
                self.tier += 1
            return self._smooth(chosen)
        chosen, far_best = self._select(cands, self._gate_threshold())
        if chosen is None and far_best is not None:
            # far 链必须是同一个物体: 位置跳变超连续门则
            # 计数重启, 不同假候选接力凑不满接管。
            if cfg.far_cont_max and self.far_hist and \
                    abs(far_best[0] - self.far_hist[-1][0]) \
                    + abs(far_best[1] - self.far_hist[-1][1]) \
                    > cfg.far_cont_max:
                self.far_n = 0
                self.far_hist = []
            self.far_n += 1
            self.far_hist.append((far_best[0], far_best[1]))
            # 一致性提前接管 (弱分远候选只许此路); streak
            # 兜底仍须 far_score, 防弱假候选凑满接管。
            if (self.far_n >= cfg.far_streak
                    and far_best[3] >= cfg.far_score) or \
                    (self.far_n >= 2 and self._far_coherent()):
                weak = far_best[3] < cfg.b_face
                self._reset()
                chosen = far_best
                if weak:
                    self.tier = 2
        elif chosen is not None or far_best is None:
            self.far_n = 0
            self.far_hist = []
        if chosen is None:
            if self.consec > 0:
                self.consec -= 1
            self.miss += 1
            self.coasting = False
            if self.miss >= cfg.miss_reset:
                self._reset()
                return None
            return self._coast()
        self.miss = 0
        self.coasting = False
        self.consec += 1
        if self.tier < 3 and self.consec % cfg.tier_every == 0:
            self.tier += 1
        return self._smooth(chosen)

    # ---- 环节5: 前导补偿(速度EMA+骤停衰减+反向机动+软门) ----
    def _lead(self, out):
        cfg = self.cfg
        self.hist.append((self.c0[0], self.c0[1]))
        del self.hist[:-max(cfg.slope_len, cfg.detect_len)]
        if len(self.hist) >= cfg.slope_len:
            h = self.hist[-cfg.slope_len:]
            if cfg.slope_len == 7:
                # 7点最小二乘斜率: 噪声sd约0.53px/帧(5点约0.82)
                vi = [_rdiv((-3 * h[0][i] - 2 * h[1][i] - h[2][i]
                             + h[4][i] + 2 * h[5][i] + 3 * h[6][i]) * 256,
                            28) for i in (0, 1)]
            elif cfg.slope_len == 6:
                vi = [_rdiv((-5 * h[0][i] - 3 * h[1][i] - h[2][i]
                             + h[3][i] + 3 * h[4][i] + 5 * h[5][i]) * 256,
                            35) for i in (0, 1)]
            else:  # 5点最小二乘斜率
                vi = [_rdiv((-2 * h[0][i] - h[1][i]
                             + h[3][i] + 2 * h[4][i]) * 128, 5)
                      for i in (0, 1)]
        elif self.consec_chosen >= 3 and self.c2 is not None:
            vi = [(self.c0[i] - self.c2[i]) * 128 for i in (0, 1)]
        elif self.consec_chosen >= 2 and self.c1 is not None:
            vi = [(self.c0[i] - self.c1[i]) * 256 for i in (0, 1)]
        else:
            vi = None
        # 检测斜率: 骤停/反转判定用短窗, 与估计长窗分离;
        # detect_len=0 时与估计斜率相同。
        vd = vi
        if vi is not None and cfg.detect_len \
                and len(self.hist) >= cfg.detect_len:
            h = self.hist[-cfg.detect_len:]
            vd = [_rdiv((-2 * h[0][i] - h[1][i] + h[3][i]
                         + 2 * h[4][i]) * 128, 5) for i in (0, 1)]
        if vi is not None:
            d = min(self.vel_n + 1, cfg.vel_div_cap)
            for i in (0, 1):
                vel = self.vel[i]
                if self.vel_n == 0:
                    vel = vi[i]
                else:
                    vi_i = vi[i]
                    if vel * vd[i] < 0 \
                            and abs(vd[i]) >= cfg.reversal_gate:
                        # 强反转证据: 速度直接转向, 平滑随后放松
                        vel = _tdiv(vd[i], 2)
                        self.man = cfg.manoeuvre_frames
                    elif abs(vel) > cfg.stop_min and (
                            vd[i] * vel < 0
                            or abs(vd[i]) * 100 < abs(vel) * cfg.stop_ratio):
                        # 慢轴斜率噪声相对速度大, /2 误砍频繁;
                        # 温和衰减 2/3, 快轴保持 /2 保骤停响应。
                        if abs(vel) <= cfg.stop_decay_slow_vel:
                            vel = _tdiv(vel * 2, 3)
                        else:
                            vel = _tdiv(vel, 2)
                        # 触发帧改用检测斜率更新, 防长窗旧斜率
                        # 把已衰减速度再拉回去(骤停峰值来源)。
                        vi_i = vd[i]
                    vel += _rdiv(vi_i - vel, d)
                self.vel[i] = vel
            self.vel_n += 1
        res = [out[0], out[1], out[2]]
        span = max(1, cfg.lead_gate_hi - cfg.lead_gate_lo)
        for i in (0, 1):
            av = abs(self.vel[i])
            if av <= cfg.lead_gate_lo:
                continue
            g = 1000 if av >= cfg.lead_gate_hi else \
                (av - cfg.lead_gate_lo) * 1000 // span
            lead = _rdiv(self.vel[i] * cfg.lead_milli * g, 256000000)
            lead = max(-cfg.lead_cap, min(cfg.lead_cap, lead))
            # 前导渐入: 滞后未累积到稳态前按连续选中帧数缩放
            ri = self.consec_chosen - 2
            if 0 <= ri < len(cfg.lead_ramp):
                lead = _rdiv(lead * cfg.lead_ramp[ri], 1000)
            res[i] = out[i] + lead
        return tuple(res)

    # ---- 环节6: 显示层alpha-beta(只动显示框, 不动关联/驱动) ----
    def _display(self, res):
        cfg = self.cfg
        if cfg.disp_gain >= 1000:
            self.disp = None
            return res
        if self.disp is None or self.consec_chosen <= 1:
            # 新轨/接管首帧直接同步, 显示不拖尾
            self.disp = [res[0] * 1000, res[1] * 1000]
            self.disp_prev_vel = list(self.vel)
            return res
        out = [0, 0]
        for i in (0, 1):
            pv, v = self.disp_prev_vel[i], self.vel[i]
            if cfg.disp_snap_vel and abs(pv) > cfg.disp_snap_vel and \
                    (v * pv < 0 or abs(v) * 5 < abs(pv) * 3):
                # 速度塌陷/反号: 显示同步核心输出, 防骤停拖尾
                self.disp[i] = res[i] * 1000
            else:
                # 速度前馈预测(milli-px) + 创新自适应增益吸收
                pred = self.disp[i] + _rdiv(v * 1000, 256)
                innov = res[i] * 1000 - pred
                k = cfg.disp_gain
                if cfg.disp_adapt_milli:
                    k += (1000 - k) * min(
                        1000, abs(innov) * 1000
                        // cfg.disp_adapt_milli) // 1000
                self.disp[i] = pred + _rdiv(innov * k, 1000)
            out[i] = _rdiv(self.disp[i], 1000)
        self.disp_prev_vel = list(self.vel)
        return (out[0], out[1], res[2])

    def step(self, cands):
        out = self._step_core(cands)
        if out is None:
            self.disp = None
            self.disp_prev_vel = [0, 0]
            self.drive = False
            self.vel = [_tdiv(v * 4, 5) for v in self.vel]
            self.consec_chosen = 0
            self.hist = []
            self.prev_chosen = False
            return None
        if self.coasting:
            # 滑行帧显示同步滑行输出(不叠加显示滤波滞后)
            self.disp = [out[0] * 1000, out[1] * 1000]
            self.disp_prev_vel = list(self.vel)
            self.drive = False
            self.consec_chosen = 0
            self.hist = []
            self.prev_chosen = False
            return out
        if not self.prev_chosen:
            self.consec_chosen = 0
            self.hist = []
            if self.consec <= 1:
                self.vel = [0, 0]
                self.vel_n = 0
        # 驱动确认须位置连续: 选中点跳出关联门(换轨/远接管)时
        # 重新计数,首帧不驱动——防假锁恢复期假驱动。
        if self.hist:
            gate = max(20, self.c0[2] * self.cfg.assoc_gate // 1000)
            if (abs(self.c0[0] - self.hist[-1][0])
                    + abs(self.c0[1] - self.hist[-1][1]) > gate):
                self.consec_chosen = 0
                self.hist = []
                self.vel = [0, 0]
                self.vel_n = 0
        self.prev_chosen = True
        self.consec_chosen += 1
        self.drive = self.consec_chosen >= 2
        # 驱动 innovation 门: 选中与运动不一致时只显示不驱动
        # (首帧假锁后随机假候选接力是假驱动实证根因)。
        if self.consec_chosen == 2 and self.c1 is not None:
            if abs(self.c0[0] - self.c1[0]) \
                    + abs(self.c0[1] - self.c1[1]) \
                    > self.cfg.drive_jump_max:
                self.drive = False
        elif self.consec_chosen >= 3 and self.c1 is not None:
            px = self.c1[0] + _rdiv(self.vel[0], 256)
            py = self.c1[1] + _rdiv(self.vel[1], 256)
            if abs(self.c0[0] - px) + abs(self.c0[1] - py) \
                    > self.cfg.drive_innov_max:
                self.drive = False
        res = self._lead(out)
        self.last_lead = (res[0] - out[0], res[1] - out[1])
        return self._display(res)
