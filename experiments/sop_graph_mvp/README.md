# 业务图谱与SOP协同规划最小原型

对应题目：**面向设备订阅异常诊断的业务图谱与SOP协同规划方法研究**。日期：2026-11-30。

这是可运行的离线工具回放原型，包含业务建模、规划执行、对照评分与真实模型接口。没有重新执行生产集群或把旧捕获称作新线上实验。

## 已实现的四部分

1. 三个业务SOP：[目标数据不更新](sops/no_update.json)、[间歇接收与重连](sops/intermittent.json)、[字段或模式异常](sops/fields_mode.json)。变量、前置依赖、目标证据、适用条件、工具、分支和成本均为结构化数据，分支实际改变后续检查。
2. [扩展业务图](graph/business_graph.json)及[结构图解](SCHEMA.md)：保留历史六类实体，补Application、ConsumerSession及应用—规则—通道—设备、会话—规则—Consumer等关系；共225节点、302边、7个独立作用域。声明、配置、推断和观测分开。Producer候选映射不当作实际连接证明。
3. [协同规划模块](engine.py)：图绑定、SOP前置检查、证据目标依赖闭包、按相对成本选步、当前绑定内局部重评、条件分支及按作用域/绑定/窗口/版本缓存。缺关系或证据保留UNKNOWN。控制器不读取任务id或gold。
4. [对照实验](REPORT.md)：同图、SOP、工具和公共领域校验器下比较相关SOP完整执行、参数化规则SOP、协同规划；另外比较共同最终LLM判读及自行选工具的ReAct。方法持平和模型失败均保留。

## 运行

在仓库根目录使用Python 3.10或以上版本。离线回放仅需标准库，冻结fixtures足够运行，不要求原业务工程在线。

```bash
python3 experiments/sop_graph_mvp/run.py --output /tmp/sop_graph_replay.json
python3 experiments/sop_graph_mvp/score.py --input /tmp/sop_graph_replay.json --output /tmp/sop_graph_score.json
python3 experiments/sop_graph_mvp/tests/review_independent.py
python3 -m unittest discover -s experiments/sop_graph_mvp/tests -p 'test_*.py'
```

图与数据重建使用`build_data.py`，需要原capture、研究复现zip及本地历史资料，来源路径和SHA见[来源清单](fixtures/source_manifest.json)。它不是自动在线采集器。图中的时间信息部分保存在attrs，部分由scope追溯来源清单；没有完整时间有效期，也不是全局一致快照。

真实模型调用需要原工程配置，适配器读取其`get_settings()`，不输出密钥。先审阅[发送范围](EXTERNAL_DATA_PREVIEW.md)和[完整提示预览](results/llm_prompt_preview.json)。以下命令实际调用外部服务并产生供应商费用；本轮已取得用户对指定资料、目的地和上限的明确授权。

```bash
python3 experiments/sop_graph_mvp/run_llm.py --dry-run --output /tmp/sop_graph_prompt_preview.json
python3 experiments/sop_graph_mvp/run_llm.py --output /tmp/sop_graph_new_llm_run.json
python3 experiments/sop_graph_mvp/score.py --input /tmp/sop_graph_new_llm_run.json --output /tmp/sop_graph_new_llm_score.json
```

计划最终判读6任务×3策略=18次；ReAct另4任务最多各7次，合计最多46次。每请求最多900输出token，无自动重试。实际usage原样保存，失败计入、缺测不估算，reasoning与cache子项不重复加到总量。运行结果默认路径会覆盖同名文件，复跑请指定新路径。

本轮实际执行37次、388,738 total tokens；另有1次无业务数据连通性预检、82 tokens。共同4任务标签匹配均3/4，模型调用每种程序方案4次、ReAct19次。协同尚未超过规则；截断、格式失败及理由来源混淆详见报告。

仅重算已保存模型结果、不产生网络请求：

```bash
python3 experiments/sop_graph_mvp/analyze_llm.py
python3 experiments/sop_graph_mvp/audit_results.py
```

## 资料与结果

- [研究方案](../../业务图谱与SOP协同规划研究方案.md)：论文研读、方法、SOP/图构建与论文大纲。
- [协议](PROTOCOL.md)：公共接口、公平条件、数据与指标。
- [实验报告](REPORT.md)：结果、失败、限制和下一步研究判断。
- [独立审查](REVIEW.md)：原型问题、修正、机制反事实及独立复跑。
- [确定性输出](results/deterministic.json)、[确定性评分](results/score.json)、[模型请求及输出](results/llm_run.json)。

9个开发任务包含相关捕获切片、同一机制重复、历史客户端对照及合成边界；不代表9个独立事故或留出测试。三种确定性方法均9/9，且查询与相对成本持平，只能说明此版能完整执行，尚未证明协同规划有增益。公共校验器相同，不能把已知规则判定能力当作规划算法创新。
