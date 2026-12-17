# E2：复杂任务与 SOP 库扩容离线实验

围绕同一“目标订阅数据接收异常”，检验多原因、多候选、共享检查与SOP数量的影响。先看[协议](PROTOCOL.md)和[24份SOP目录](SOP_CATALOG.md)，实际完成后看[报告](REPORT.md)和[离线曲线](results/curves.html)。所有数据世界为明确标注的合成机制任务，历史捕获只作接口参考。

## 文件与接口

- `build.py`：部署优先的任务、观测和独立参考构建；`catalog.py`及`sops/`：24份人工结构化流程。
- `binding.py`：同事实的完整图遍历与独立SQLite JOIN。
- `engine.py`：对象/窗口/版本隔离的工具回放、步骤依赖、条件分支、共享及有界调度。
- `evidence.py`：方法共用的公开领域判读；`support.py`：评分侧独立证据支持检查。
- `run.py`、`score.py`、`report.py`：流式执行、逐目标评分、报告及完全离线交互曲线。
- `test_mechanisms.py`：机制与反例验证；`freeze.py`、`audit.py`：冻结和完整矩阵审计。
- `fixtures/public_cases.json`：方法可见任务、图和模拟工具后端。后端仅由实际Replay请求读取。
- `fixtures/gold.json`、`index.json`：评分参考和分组/划分；分组元数据不传给规划器。
- `fixtures/source_audit.json`：历史接口来源和合成边界；`sop_examples.json`：48份适用/排除例。
- `ORIGINAL_MANIFEST.json`：192个原文件哈希；`FREEZE.json`：本版运行前冻结。

任务公开结构包括scope、统一symptoms、anchors、targets、window、version、available_tools；不提供正确session/consumer或原因。工具返回execution、observation_point、subject、scope、window、version、coverage、data。结果逐目标保存status、binding_status、候选、引用、缺口、首次充分证据查询序号，并保留请求与归属SOP步骤。

## 复现已冻结版本

仓库根目录，Python 3.10+标准库与SQLite JSON函数即可。没有Docker或模型调用，不会改原实验。输出已存在时运行器拒绝覆盖，请另选路径。

```bash
python3 experiments/sop_graph_scaling_e2/test_mechanisms.py
python3 experiments/sop_graph_scaling_e2/freeze.py --check
python3 experiments/sop_graph_scaling_e2/run.py --split evaluation --output /tmp/e2_evaluation.jsonl.gz
python3 experiments/sop_graph_scaling_e2/score.py --input /tmp/e2_evaluation.jsonl.gz --output-prefix /tmp/e2_evaluation
python3 experiments/sop_graph_scaling_e2/audit.py --input /tmp/e2_evaluation.jsonl.gz --output /tmp/e2_audit.json
```

`report.py`默认读取保存的评估评分，只重写本实验的派生报告与曲线，不发请求。压缩JSONL保留完整轨迹，可用Python gzip逐行读取。开发与评估分别保存，报告不混用两者。

从冻结fixture直接复跑不需要外部历史目录。重建使用`build.py`，需要仓库中已有run03接口参考；旧文件基线已保存，不再依赖最初的/tmp清单。重建后通过冻结哈希验证一致性。新规则或任务应放入新版本，不覆盖本版结果。

## 解读

四个主对照共享事实、证据语义、早停和缓存。24份SOP是8核心调查目标及16专门适用条件，不等于24个独立机制。主成本是模拟底层查询数；Python耗时、人工权重、返回字节不代表线上性能或费用。收益需同时看质量，低预算失败和保留歧义不是查询节省。
