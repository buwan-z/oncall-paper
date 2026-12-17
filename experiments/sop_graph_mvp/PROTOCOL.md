# SOP—业务图协同规划最小闭环协议 v1

日期：2026-11-30。此目录独立，不修改前轮pilot、原工程和旧开题。

## 公共接口

- Task：scope、symptoms、anchors（Application/Device/DataChannel/ConsumerSession的名称或ID）、window、tool_budget、available_tools。id只供加载及评分，planner/解释器不接收id。
- Graph：nodes/edges带scope、fact_class（declaration/configuration/inferred/observed）和source，部分时间在attrs，另可按scope追溯来源清单，不具完整有效期。六类原实体扩展Application/ConsumerSession；规则不代表活跃会话。跨scope边禁止grounding，缺映射/多候选保留unknown。
- SOP：variables、applicability、steps；每步有prerequisites、provides、tool、branches、source、cost。条件为数据表达式，不以task id决定。
- ToolRequest：tool、scope、bindings、window、version。叶工具返回公共payload与provenance；公共领域校验器据此推导claims，成本按叶调用累计。解析与最终判定三方法共用。
- Plan：所选SOP、当前就绪步骤、缺失绑定、执行/复用轨迹、公共证据及缺口。图grounding与SOP前置依赖实际驱动可执行动作。

## 三方法

full_sop：仅选症状相关SOP，使用相同图与工具，按已就绪的SOP顺序尽量完整取证；已知不可用工具跳过并记缺口。
parameterized_rule_sop：相同适用SOP与图，固定人工优先序，证据足够即可停止。
graph_sop：同一候选步骤，以未满足证据需求、依赖闭包和cost选择就绪检查；初始图grounding取得绑定，缺绑定报告缺口，结果后重新局部更新就绪集合。首版不实现模型动态扩图。

三者均可复用相同scope/绑定/窗口/版本的结果。缓存不跨scope；新证据重算当前binding的判定和已完成步骤分支，不重算其他binding，尚非逐claim的依赖失效算法。full_sop不能被故意安排执行所有不相关SOP或不可用工具。强基线持平也必须报告。

## 数据与评价

历史2026-10-26集群冻结图来自研究复现zip，scope独立；旧run02/03/04 Docker捕获分别独立scope，不混成实时集群图。复制/提取的数据保留来源SHA。仅回放旧capture，不当新线上实验。历史重构和机械夹具明确synthetic/history_based。

公共工具解释器根据原始规则、会话、输入台账和WS内容推导claims，不读取gold/隐藏标签。gold仅scorer读取。原a/ab反例由前轮人工提出，不能称本轮自动发现。无中间trace，不宣称代码根因准确定位。无数据/未知生效规则不强判；控制面503与交付同时发生时分别陈述。

单位为开发任务/相关回放切片，不当独立事故。报告标签匹配、参考检查覆盖（工具集合，非语义证据充分性）、叶调用、相对cost（人为检查权重，非货币）、未知与延迟；通过机制检查验证错scope/错绑定、依赖与缓存隔离。开发任务没有留出泛化结论。

## LLM

提供OpenAI兼容适配器，实际配置由原工程get_settings读取，不输出/存储密钥。结构化对照后，M01/M02/M04/M05/M06/M08六个安全任务对三策略共用final-LLM，共18次；M01/M02/M04/M06另运行ReAct，每任务最多7次，合计最多46次，每请求max_tokens=900、temperature=0，无自动重试。

ReAct使用相同图、三个SOP与公共工具。初始grounding与三策略共用并计入叶成本；随后只约束scope、绑定、工具可用性和预算，不强制SOP就绪步骤，也不调用公共领域校验器替其推导结论。模型可以直接使用图里的配置或会话信息，随时finish；省略某个参考工具不直接等于诊断错误。

只发送生成/受控模拟数据、去地址的Docker回放摘要及公共SOP，不发送旧集群真实名称/地址或凭据。保存实际usage原字段，reasoning/cache是子项不重复累计；usage缺失标missing，不以字数估token。无价格核验不编货币费用。此项是同模型最终判读对照，不冒充LLM独立生成全部计划。

首次外发命令被自动审批拒绝；用户随后明确同意预览中的数据范围、DeepSeek目的地与请求上限后，命令重新审批通过。详见EXTERNAL_DATA_PREVIEW.md。正式实验之外的连通性预检1次、82 total tokens单列，不混入方法比较。

## 请求前修订 v2：真实LLM对照预算（主agent已知悉）

确定性闭环已完成，三方法均持平，不据此宣称协同增益。实际模型计划为6个控制数据开发任务×3策略共用final模型=18请求，另4任务LLM_ReAct最多7请求/任务=28；计划上限46，硬预算60，max_tokens900，无自动重试。ReAct可直接读取目标scope公开图和候选绑定，按有效scope/ID/工具白名单/预算自由选工具及finish；不强制遵守SOP就绪顺序。公共SOP供模型参考而非机械限制。候选绑定由公共图例程产生，不宣称模型自主发现绑定。Final模型只得到原始工具返回与必要契约，不得到确定性status/claims。模型失败标INVALID_MODEL_OUTPUT，不回退确定性答案。
