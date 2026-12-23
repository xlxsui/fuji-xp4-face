# Stock AF Pipeline Refinement V1（代码包）

原厂形态 AF 管线的参数与机制细化。V0 = 原厂形态基线，
V1 = 内部迭代 V2.3→V3.9 累计成果。说明、研究摘要、
字典、真机清单见 `research/stock_af_refinement/STOCK_AF_REFINEMENT_V1.md` 等。
纯整数、零依赖，合成样本自带生成。署名：irves3h。

| 文件 | 内容 |
|---|---|
| `stock_af_refinement.py` | V1 管线：`RefinementPipeline.step(cands)->(cx,cy,w)\|None`，`.drive/.coasting` 标记；参数集中 `RefinementConfig`，机型表 `BODY_PROFILES` |
| `stock_baseline.py` | V0 原厂形态基线（同口径对照） |
| `bench_stock_af_refinement.py` | 自包含 bench：V0 vs V1 六组种子三遍平均+专项场景+误差-抖动前沿 |
| `test_stock_af_refinement.py` | 自测 20 项 |

```bash
python3 test_stock_af_refinement.py
python3 bench_stock_af_refinement.py
```

接口：候选为 `(cx, cy, w, score)` 列表；返回值是显示框，
`drive=False` 表示只显示不驱动合焦。真机 AF 驱动点应取
核心+前导，显示滤波不进驱动回路（见说明页局限节）。
扩展点：`score_adjust` 小模型插口、`cost_fn` 关联代价
替换、六环节方法可单环替换。合成标定，证据 E1 封顶，
未真机；参数须真机 A/B/A 重标。
