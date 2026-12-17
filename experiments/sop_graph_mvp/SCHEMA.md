# 最小业务图与SOP绑定结构

业务图不是故障传播图。下图显示实际代码使用的主要关系；生产部署关系与受控实验重构关系分别存放于自己的scope。

```mermaid
flowchart LR
    A[Application 新增] -->|HAS_RULE| R[SubscriptionRule]
    R -->|SELECTS| C[DataChannel]
    C -->|FOR_DEVICE| D[Device]
    A -->|HAS_SESSION| S[ConsumerSession 新增]
    S -->|CAPTURES_RULE| R
    S -->|HANDLED_BY| I[Instance]
    I -->|INSTANCE_OF| M[Component]
    I -->|SCHEDULED_ON| N[Node]
    C -. PRODUCER_CANDIDATE 推断 .-> I
```

| 绑定变量 | 取得方式 | 不足时的处理 |
|---|---|---|
| application | scope内app名称或精确ID，可加app_namespace | 同名歧义保留，不任选 |
| rule/channel | HAS_RULE、SELECTS及设备/Topic条件 | 缺边产生缺口 |
| device | FOR_DEVICE及device_namespace | 缺失或多候选保留未知 |
| session | HAS_SESSION、CAPTURES_RULE、指定连接及窗口相交 | 旧图没有会话时不能补造 |
| consumer | HANDLED_BY及可选精确实例ID | 同名实例不能自动等价 |
| producer候选 | Producer映射与已有部署关系 | 候选不证明实际连接或交付 |

每个节点/关系带scope、fact_class和source。fact_class取declaration、configuration、inferred或observed；节点含实测连接事件，不代表它的每个辅助属性都经过实测。`static_contract_assumed`及`effective_rule_basis`明确标注受控契约假设，不能当生产环境实际生效版本证据。

scope在[来源清单](fixtures/source_manifest.json)对应捕获或冻结来源；部分时间在attrs，不具全量有效期。同名设备、地址和路径不跨scope合并，历史元数据不与Docker生成数据拼成一条在线链路。

SOP把上述绑定作为步骤参数，以`prerequisites`/`provides`表达前置证据，`goals.required_provides`表达调查目的，`applicability`和`branches`控制执行。调查状态及工具缓存另存，不作为业务图的固定事实写回。实现见[engine.py](engine.py)，机制反事实见[审查](REVIEW.md)。
