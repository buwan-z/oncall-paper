# E3：证据组织实验

研究问题：在相同观测下，精简和类型化组织能否减少事实来源混淆，并降低实际模型token成本？

本批已在用户明确授权后完成48次请求尝试：47次返回usage，已知total tokens合计218,783；1次传输失败的用量未知，另有14次达到2400输出上限后截断。2026-12-01启动，2026-12-02完成（北京时间）。

六个开发任务、四条件、两次重复。C1通用精简与C2业务筛选均9/12标签匹配；C2输入tokens少40.7%、总tokens少23.5%，但发生抽样间隔被解释为源端停发的错误。C3类型卡片8/12，输入比C2多33.0%，且出现实际字段遗漏。本轮未证明类型卡片优于强简单基线。

[完整实验报告](REPORT.md) · [全部原始请求和usage](results/model_run.json) · [主评分](results/score.json) · [主Agent逐条审阅](results/semantic_review.json)

| 条件 | 含义 |
|---|---|
| C0_raw | 已取得的目标任务原始工具返回 |
| C1_generic_compact | 相同信息的无损紧凑JSON |
| C2_business_selected | 按任务需要选取工具和字段，保留目标观测、反证与缺口 |
| C3_typed_cards | C2相同事实加观测位置、类型和原始引用的显式卡片 |

配对关注：源端与客户端接收空档；注册503与目标接收；订阅声明与实际生效契约。合成反事实和观测隐藏单列，六任务不代表六个独立事故。该实验评价固定证据后的判读，不评价动态取证规划。

- [实验协议](PROTOCOL.md)
- [本批发送范围与请求预算](EXTERNAL_DATA_PREVIEW.md)
- [全部24份提示预览](results/prompt_preview.json)
- [数据与提示构建](build.py)、[组织逻辑](materials.py)
- [模型运行器](run.py)、[评分器](score.py)、[离线检查](test_evidence.py)
- [严格评分限制](SCORING_LIMITATIONS.md)、[引用敏感性分析](results/citation_sensitivity.json)、[证据覆盖反例](results/coverage_counterexample.json)

只做本地检查：

```bash
python3 experiments/evidence_organization_e3/test_evidence.py
```

本批已完成，以下命令仅重新分析已保存输出，不调用API：

```bash
python3 experiments/evidence_organization_e3/score.py
python3 experiments/evidence_organization_e3/sensitivity.py
python3 experiments/evidence_organization_e3/audit.py
python3 experiments/evidence_organization_e3/report.py
```

`run.py`才会调用外部模型，且本批48次上限已用完，不能把上述分析命令的复跑视为新批API授权。运行器使用原工程DeepSeek配置，严格检查目的地、模型、48次请求和预览一致性；输出文件已存在时拒绝覆盖或隐式重跑。

评分区分标签匹配、事实值、引用可见与引用是否支持该事实；不把结构化评分等同于自由文本解释全部正确。所有失败和实际usage保留。C1是无损紧凑基线，不声称代表最强通用摘要系统；C3可能增加token，收益须由实际结果判断。

11项事前离线检查及3项事后分析器检查通过。48份实际提示与预览一致；原首版冻结结果未改动。严格引用评分存在格式和组合引用局限，事后分析单列，不替换主结果。新增实验数据为相关回放和合成反事实，不能算六个独立事故。
