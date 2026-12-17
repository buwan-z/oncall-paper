# 对象绑定—步骤需求—主动补查闭环

本地验证SOP依赖是否能提出业务关系缺口，驱动补查、追加调查图事实、重新绑定并恢复执行。入口：[协议](PROTOCOL.md)、[SOP](sop.json)、[结果报告](REPORT.md)、[逐步实例](WALKTHROUGH.md)。

## 组成

- `build.py`：部署优先的200个合成任务和6个历史捕获保守回放，输入、后端、gold、分组分文件保存。
- `runtime.py`：带观测资格的关系绑定、原子图补丁、版本/作用域隔离、字段验收及隔离回放后端。
- `engine.py`：通用SOP反向需求推导与固定条件规则；记录补查前后重绑和停止原因。
- `sop.json`：`field_verdict → contract + samples → session + consumer → client`的需求与提供者。
- `run.py` / `score.py` / `report.py`：有界执行、独立参考与证据评分、报告及可复核轨迹。
- `test_loop.py`：独立手工案例、错误证据、配置声明、字段投影、冲突、预算和变形检查。
- `freeze.py` / `audit.py`：冻结输入与代码、核验原文件、请求响应和完整矩阵。

本轮零新增外部模型、Docker或生产请求。合成attestation来自受控假设；旧捕获没有实际缓存生效版本，不伪造为充分证据。静态图与一次补查是消融，固定条件补查是强基线。

## 复现

Python 3.10+标准库，仓库根目录运行：

```bash
python3 experiments/active_binding_loop/test_loop.py
python3 experiments/active_binding_loop/freeze.py --check
python3 experiments/active_binding_loop/run.py --output /tmp/active_binding_runs.jsonl.gz
python3 experiments/active_binding_loop/score.py --input /tmp/active_binding_runs.jsonl.gz
```

运行器拒绝覆盖已有轨迹。评分命令写本目录派生results，保留原始记录；报告命令只分析保存的评分。`audit.py`核验本目录默认runs与details，临时复跑评分后如需审计默认批次，请先用默认runs重新评分。

原数据和SOP冻结不覆盖；修改方法应新建版本。不同预算、布局和旧捕获切片不能计成独立真实事故。本轮验收机制可行性，并检验是否与完整规则持平，不将功能正确性自动当作新颖性证明。
