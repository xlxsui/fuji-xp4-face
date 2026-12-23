# AF5 RC1 · 第五窗与短时跟踪

本目录提供 Cortex-A7 整数推理和跟踪接管策略。机型接点由 [GFX100S 工程](https://github.com/xlxsui/gfx100s-firmware/tree/main/src/face_detection/af5) 提供。Rust XP4 原始评分模型和 V1.9 调度仍可单独运行。

## 调用顺序

- 每个检测会话独占一个 Af5 工作区。开启检测、切换场景和取消请求后调用 af5_reset。
- af5_step 输入 640×480 YYUV 和原图坐标的 AF 点、候选。已有脸优先，短时丢失时使用 7×7 去均值亮度模板，在五个位置比对。第三轮复核眼睛，最长保持到第九轮。
- 第 12、18、24 轮按证据调度 40、56、80 像素半径的热图窗口。probe 为下一次 320×240 定向复核的姿态掩码，复核帧通过 weak 返回原图坐标。眼搜索回调返回 0 表示无眼，1 表示有眼，2 表示双眼几何通过。
- 第 24 轮且近 12 轮有其他候选时，中心分类器先检查 128 像素窗，预测宽 56～64 像素才启动 160 像素窗，交并比至少 0.45。返回 1 为补搜、2 为接管、3 为独立确认，0 沿用原有结果。

## 来源和测试

heat.inc 与 weights_v14.h 来自 joker08267 的 [GFX100S PR #5](https://github.com/xlxsui/gfx100s-firmware/pull/5)，保留 R2 Lite 整型热图并采用正向采样。network.inc、direct.h 是单独训练的 32×32 中心回归网络，使用 WIDER FACE 的 2850 张训练图和 288 张校准图，留出本轮侧脸图。

使用 Python、Unicorn 和带 LLD 的 Clang 运行独立测试。

~~~sh
python firmware/af5/test_arm.py --clang clang
~~~

404 组局部请求中，热图脸眼分数与位置、两档中心网络分数与位置分别有 404 组、404 组、404 组与量化参考一致。

## AF5 RC3 中心网络

采用 irves3h 的 [XP4 PR #5](https://github.com/xlxsui/fuji-xp4-face/pull/5) 快速点积。对具备 DSP 扩展的 ARM 目标启用四路点积，显式对齐权重与激活缓冲。单通道首层使用标量计算，定义 AF5_SCALAR 可在编译时切回完整标量内核。沿用原有补搜调度、阈值及眼点处理。

Cortex-A7、Clang -Os 的 ARM 指令回放中，128 窗单次中心预测从 1,340,166 条降至 1,262,249 条，160 窗从 1,315,590 条降至 1,237,673 条。代码增加 88 字节，工作区大小保持不变。
