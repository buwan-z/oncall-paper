# 两个拟创新点的小实验

2026-12-02。对应“面向诊断结论的证据适用性约束”与“保持结论支持条件的低成本证据组织”。

- [实际实验报告](REPORT.md)：设计、结果、反例与论文意义。
- [事前协议及事后加严说明](PROTOCOL.md)。
- [证据契约](contracts.json)、[约束检查器和手写基线](contract_engine.py)、[选择器](selection.py)。
- [构建数据](build.py)、[执行](run.py)、[评分](score.py)、[检查](test_mechanisms.py)。

实验A：20个开发案例×3方法；完整约束和完整手写规则均20/20，去除覆盖/生效约束的消融13/20，出现7次无充分依据的确定判断。

实验B：12个任务、21个指定结论，最终5方法。联合选择保留12/12任务及全部结论/缺口，载荷从23,562降至13,220字节；规则选择＋联合去重同样达到13,220字节，未观察到独有算法增益。

这些是结构化结论和本地载荷选择的开发性先导，没有新线上事故或LLM调用。字节不等于token。覆盖证明来自受控采集假设或标明的合成干预，未验证采集器静默丢记录、伪造元数据或自由文本主张抽取。

```bash
python3 experiments/claim_contract_pilot/run.py --output /tmp/claim_pilot_runs.json
python3 experiments/claim_contract_pilot/score.py --input /tmp/claim_pilot_runs.json --output /tmp/claim_pilot_score.json
python3 experiments/claim_contract_pilot/test_mechanisms.py
```

只需Python标准库。冻结fixtures可以直接运行；`build.py`重建需要已有E3本地数据。默认运行会写目录内结果，复跑保留本批时使用上面/tmp输出。初始四个B方法的结果单列在results/initial_runs.json；后来追加更强的规则联合去重基线，原结果保留。
