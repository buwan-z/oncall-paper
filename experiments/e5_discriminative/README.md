# E5 改进版：17 类设备订阅故障

[实验协议](PROTOCOL.md) · [结果](REPORT.md) · [输入摘要](manifest.json) · [上一版 E5](../end_to_end_e5/REPORT.md)

本版复用既有 17 类排障观测和独立评分器。三种程序策略只更换选步。ReAct 使用同一批只读事实和初始会话证据，之后自主查询并强制作出最终答复。程序核验结论后，模型从可用呈现选项中组织说明，原始标签、会话、缺口和证据记录保留供评分。

## 复现

在本目录运行。离线比较及评分使用 Python 3.10+ 标准库。

```bash
python3 -m unittest -v test_e5_discriminative.py
python3 compare.py offline --output /tmp/e5-v2-offline.json
python3 compare.py summary --offline /tmp/e5-v2-offline.json --output /tmp/e5-v2-score.json
```

已缓存本地推理模型时，运行选定的 29 条任务。所有模型交互限于回环端口。

```bash
python3 compare.py model --ports 11434 --output /tmp/e5-v2-local.json
python3 compare.py summary --offline /tmp/e5-v2-offline.json --model /tmp/e5-v2-local.json --output /tmp/e5-v2-all.json
```

输出路径上的已完成模型任务作为检查点。使用新输出路径可整批复跑。程序检查冻结的代码、数据和来源摘要。结果明细包含查询轨迹、证据、模型选择的显示顺序和原始模型请求。
