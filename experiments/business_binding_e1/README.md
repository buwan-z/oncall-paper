# E1：业务对象绑定实验

研究点：多候选、namespace、会话时间、精确身份和缺失关系如何影响SOP参数绑定。

- [事前协议](PROTOCOL.md)：输入/输出、数据、方法和评分规则。
- [实际报告](REPORT.md)：结果、失败、边界与论文含义。
- [方法实现](binders.py)：冻结首版适配、完整图遍历、同语义SQLite、两个约束消融。
- [案例生成](build_cases.py)：先创建部署记录和参考，再投影为图，方法不读gold。
- [实验入口](run.py)、[评分](score.py)、[报告生成](summarize.py)、[检查](test_binding.py)。

仅需Python 3.10+标准库及SQLite JSON函数。以下命令不调用外部模型或生产集群：

```bash
python3 experiments/business_binding_e1/run.py --output /tmp/e1_runs.json
python3 experiments/business_binding_e1/score.py --input /tmp/e1_runs.json --output /tmp/e1_score.json
python3 experiments/business_binding_e1/test_binding.py
```

冻结fixtures可直接复跑。重建fixtures使用`build_cases.py`，历史参考还需要本机旧capture路径；来源见fixtures/provenance.json与原首版source_manifest。默认run/score/summarize会写目录内同名结果，保留本次结果时使用上面的/tmp参数。

本轮330个机械生成案例＋9个历史兼容回放，五方法共1695条结果。完整约束图与SQLite均330/330；冻结首版210/330。历史回放全部9/9。没有新线上故障、没有LLM请求，0新增API tokens。

这是开发与机制验证，不是330个独立真实事故。结果支持把业务约束做好，尚未证明图优于强规则；不把原型边界修复等同于方法创新。
