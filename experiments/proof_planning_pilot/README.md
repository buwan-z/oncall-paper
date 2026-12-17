# 证据组合与成本前瞻：方法搜索

目标是找到相对具体强规则策略的可重复收益，而不是确保某个方法胜出。原E2保持冻结，本目录只读复用其输入、判定与评分。先看[报告](REPORT.md)、[协议](PROTOCOL.md)与[来源](SOURCES.md)。

## 方法

1. original_rule / original_adaptive：原E2固定优先级与当前目标数/成本启发式。
2. tuned_static：开发组有限搜索选优的固定排序。
3. tuned_conditional：额外允许利用已观察重连、503等条件调整下一步的增强规则。
4. proof_progress：补齐结论证据组合的进展/成本，不重复计算多个SOP对同一目标的收益。
5. cost_rollout：用相容开发记录预测未来观测，前瞻两步，并以增强规则估计剩余成本；陌生前缀退回规则。先验不参与最终答案判定。

## 文件

- adapter.py：只读AST选择钩子；绑定、步骤合法性、证据、共享、停止和输出不改。
- policies.py：固定、增强条件与证据组合策略。
- model.py：开发世界模拟器、观测签名、条件经验先验和多步前瞻。
- search.py：开发组有限搜索与选参；SELECTION.json保留选择及源码哈希。
- evaluate_search.py：完整方法比较与机制族先验移除压力测试；评估前写EVALUATION_FREEZE.json。
- test_planning.py：接口隔离、模拟器与实际执行一致性、独立证据支持等检查。
- audit_results.py：冻结、逐条响应、独立评分和完整矩阵核验。
- results/search_final.json：全部开发搜索；evaluation.jsonl.gz：完整实际请求轨迹；score.json与summary.csv：分组和配对结果。

只用Python标准库，所有操作离线。训练模型从开发组已有工具观测构建；规划时不能查看本任务未调用的工具返回。原E2数据已公开，因此结果是探索，不是新盲测。

## 复跑

```bash
python3 experiments/proof_planning_pilot/test_planning.py
python3 experiments/proof_planning_pilot/audit_results.py
```

从头搜索可给search.py新的--output路径；现有搜索、选择和评估结果应保留，修改方法或重新评估使用新版本目录。评估运行器拒绝覆盖已有轨迹。report.py只分析已保存评分并重写派生报告与CSV，不调用模型。

结果需要同时查看正确性、真实请求计数、人工权重成本、规划CPU和先验迁移。超过某一规则排序不等于超过任意规则程序，也不直接建立论文新颖性。
