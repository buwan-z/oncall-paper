# 论文材料与实验

## 业务图谱与SOP协同规划

当前工作题目：**面向设备订阅异常诊断的业务图谱与SOP协同规划方法研究**。2026年11月30日开始实现，作为独立工作稿和最小原型，不替换正式开题正文。

首版已完成三个SOP、扩展图、规划器、离线回放和37次真实模型请求。24项机制/接口检查通过；当前确定性对照与强规则持平，尚未证明协同方法独有增益。实际结果、模型失败和解释错误据实保留。

- [研究方案与论文研读](业务图谱与SOP协同规划研究方案.md)：Flow-of-Action、EoG的方法，业务SOP和图谱构建，以及实验设计。
- [最小原型入口](experiments/sop_graph_mvp/README.md)：三个SOP、图谱扩展、规划器及运行方式。
- [对照实验报告](experiments/sop_graph_mvp/REPORT.md)：同资料、同工具下的实际结果和限制。
- [独立审查](experiments/sop_graph_mvp/REVIEW.md)：问题、修正和复核记录。

历史集群图、受控链路捕获及客户端实验分别保留来源与作用域；工具回放不等同于新线上实验，开发任务的结果不作为泛化结论。

## F01–F17 排障对照与本地 Qwen

比较文字 Runbook、本地 Qwen 和精简程序，验证实际会话绑定、证据覆盖以及按已证实的阻断点限制后续查询。分场景保存实采、历史捕获和夹具来源。

- [实验说明与复现](experiments/runbook_comparison/README.md)
- [实际结果与论文贡献](experiments/runbook_comparison/REPORT.md)

## 发布订阅链路交付验证先导

本轮研究题目：**面向设备发布订阅链路的端到端交付验证与故障定位方法研究**。实验与论文研究草稿日期为2026年11月29日，属于选题先导，尚未替换原开题正文。

- [实验入口](experiments/delivery_semantics_pilot/README.md)：运行方式、输入、结果与实验边界。
- [先导报告](experiments/delivery_semantics_pilot/REPORT.md)：真实隔离捕获、对照、判定结果及失败记录。
- [论文研究草稿](experiments/delivery_semantics_pilot/PAPER_DRAFT.md)：据实整理的研究问题、拟贡献、已有实验与论文大纲。
- [独立审查](experiments/delivery_semantics_pilot/REVIEW.md)：审查问题、纠正及独立复核。

真实实验的边界为直接gRPC输入Producer，经ZeroMQ、Consumer至WebSocket；注册中心使用受控模拟服务。捕获副本的合成变异与真实链路结果分别报告。

## 原选题材料

原题：**面向运维诊断智能体的业务目标绑定与图文联合检索方法研究**。以下材料更新于2026年10月30日，本轮保留原文与原实验归档。

- [开题报告](开题报告.md)：唯一正式主稿，包含研究综述及15项参考文献、意义与两项拟创新、研究方法及技术路线。C2主例为订阅配置变更后的数据接收验收。
- [研究资料汇编](研究资料汇编.md)：业务与证据边界、设计细节、先导实验结论、风险、历史决策、已退出主线的备选及补充文献。
- [研究复现资料.zip](研究复现资料.zip)：先导实验脚本、冻结数据、正式逐题JSON结果及校验记录；另含历史审计与合成教学源码。解压后按包内README复现。

C1为目标—实例联合绑定，C2为图谱—Runbook联合检索；两项效果与独立新颖性仍待验证。原工程位于`/home/buwan/oncall/oncall-python`。
