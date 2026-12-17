# 设备实时订阅 Agent 工具清单与参数

本清单对应两套接口。论文的 **E5 改进版**有 18 个只读回放工具，程序规划器和 ReAct 使用同一份观测库。**业务 Agent** 的只读工具通过注册器访问已配置的 Kubernetes、Prometheus、日志提供方和知识库。工具的名称、参数、数据来源和计费口径按各自实现记录。

## 一、E5 改进版的 18 个回放工具

### 调用参数

程序调用 `Replay.read(action)`，唯一显式参数 `action` 是字符串。ReAct 返回 **`{"next": "ws/s1"}`** 或 **`{"next": "rules"}`**，外层校验该键是否在当前选项中，再执行同一个回放接口。反馈给模型的是证据卡，取证结束另有一次最终作答。

- **会话类 action** 采用 `工具名/会话别名`。会话别名为夹具中的 `s1` 或 `s2`。尚未绑定时两个候选均可见，取得有效的 `request` 后，候选动作收窄到实际会话。表中的 `<session>` 表示这一别名。
- **其他 action** 直接使用工具名，例如 `source`。具体查询对象由任务和观测库预先绑定，调用不传真实的 `app_id`、设备名、Topic、Pod、URL 或日期范围。
- 回放初始化需要 `task`、`records` 和 `budget`。`task` 包含 `question`、`scope`、`epoch`、`window=[start,end]` 和 `candidates`，其中候选项含 `session` 和 `consumer`。目前主组使用相对窗口 `[0,100]`，由用例生成器确定。`records` 是本用例的动作到观测映射。`budget` 是本题最多的新查询次数。
- 以下表格列出冻结用例实际可能返回的 `facts` 字段。字段随工具和场景变化。空、缺字段及 `null` 各按证据资格解释。

[动作与回放协议](/home/buwan/oncall-paper/experiments/runbook_comparison/policies.py:53) · [任务及观测生成](/home/buwan/oncall-paper/experiments/runbook_comparison/cases.py:177) · [ReAct 调用](/home/buwan/oncall-paper/experiments/e5_discriminative/compare.py:120)

### 工具名及其可能返回的字段

| 工具名 | `action` 参数 | 实际可返回的 `facts` | 可用来查什么 |
|---|---|---|---|
| `request` | `request` | `app_match: bool`、`session: str`、`consumer: str` | 实际请求的应用是否与预期一致，并绑定到哪条会话和哪个 Consumer。 |
| `ws` | `ws/<session>` | `handshake: bool`、`handshake_http: int`、`received: bool`、`sample: int`、`fields: str[]`、`registry_error: bool`、`protocol_error: bool` | 目标 WebSocket 的握手、接收、样本以及可见错误。 |
| `rules` | `rules` | `http: int`、`has_target: bool 或 null` | 运行时订阅查询是否成功，以及是否包含目标设备和 Topic。失败时目标存在性可能未知。 |
| `deployed` | `deployed` | `has_target: bool` | 目前冻结的部署声明里是否包含目标订阅，用于和运行时规则比对。 |
| `contract` | `contract/<session>` | `fields: str[]` | 用于对照目标会话输出的字段规则，当前包含历史受控实验的静态规则。 |
| `source` | `source` | `trigger_expected: bool`、`attempts: int`、`accepted: int`、`endpoint: str` | 预期是否触发发送、实际尝试和接受次数、发送目的地。 |
| `registry` | `registry` | `http: int` | 目标设备通道的地址发现请求状态。当前回放仅投影 HTTP 状态码。 |
| `broker` | `broker` | `received_event: int`、`delivery_rejected: bool` | Broker 目标事件接收和投递拒绝的观测。 |
| `mapper` | `mapper` | `endpoint: str`、`forward_attempt: int`、`received_event: null`（当前有缺失观测夹具） | Mapper 对应的订阅端点，以及事件接收或上报的线索。 |
| `dmi` | `dmi` | `rejected_event: int` | DMI 拒绝的目标事件标识，可与 Mapper 的上报事件对照。 |
| `producer` | `producer/<session>` | `running: bool`、`published_event: int` | 目标路径上的 Producer 运行状态，以及可取得的发布事件见证。 |
| `consumer` | `consumer/<session>` | `available: bool`、`observed_exit: bool`、`subscription_error_event: int`、`terminated: str` | 实际后端是否可用，是否退出、被驱逐或对目标事件报订阅错误。 |
| `ingress` | `ingress/<session>` | `requested_route: str`、`expected_route: str`、`expected_route_works: bool` | 对比实际请求路由、期望路由及对照握手结果。 |
| `application` | `application/<session>` | `sample: int`、`display_missing: bool`、`mapping_error: bool` | 目标样本是否进入应用处理，是否有展示缺失或映射错误。 |
| `node` | `node/<session>` | `ready: bool`、`resource_event: str` | 目标路径所在节点的就绪及资源事件。 |
| `edge` | `edge/<session>` | `forwarding: bool` | 目标边端路径在观测条件下是否转发。 |
| `build` | `build/<session>` | `id: str`、`protocol: str` | 实际运行构建和协议标识。 |
| `release` | `release` | `id: str`、`protocol: str` | 环境批准的构建和所需协议，可与实际运行值对照。 |

[工具定义](/home/buwan/oncall-paper/experiments/runbook_comparison/cases.py:23) · [字段构造](/home/buwan/oncall-paper/experiments/runbook_comparison/cases.py:52) · [冻结观测样本](/home/buwan/oncall-paper/experiments/runbook_comparison/fixtures/observations.json)

每条观测外层包含 `id`、`scope`、`epoch`、`window`、`coverage`、`status` 和 `facts`。本批 `status` 有 `ok` 和 `unavailable`，`coverage` 有 `complete`、`sample` 和 `none`。例如，`source` 返回 `attempts=0` 且覆盖为 `sample` 时，只能说抽样没有看到尝试。判断目标窗口内没有发送需要满足作用域、时代、时间窗和完整覆盖条件。首次执行的动作，包括取得不可用记录，都计一次查询。直接读取同一动作的缓存不再计次。

当前已有直接 gRPC 到 Producer、ZeroMQ、Consumer、WebSocket 的隔离观测，也有历史字段样本。Broker／Mapper、DMI、节点资源和构建兼容等若干情形使用场景夹具。路由和应用展示用例包含隔离观测，F12 的展示处理来自受控适配器。

[证据资格与计数](/home/buwan/oncall-paper/experiments/runbook_comparison/policies.py:66) · [实测与夹具边界](/home/buwan/oncall-paper/experiments/e5_discriminative/REPORT.md:3)

## 二、当前业务 Agent 对外登记的只读排障工具

### 公共参数与返回

工具名称和参数对象由 `OpsToolRegistry` 绑定。在 Agent 调用时，工具还要符合当前阶段、已确认对象、命名空间和集群权限。和目标冲突的参数会被拦截。

- **`cluster_id: str`** 只适用于继承集群参数的工具，长度 1～80。可省略，注册器默认使用当前已配置的集群 ID，参数须匹配该 ID。
- **`start: str | null`、`end: str | null`** 只适用于表中注明的四个窗口工具。均可省略，时间字符串必须带时区，例如 `2026-12-16T10:00:00+08:00`。传 `end` 时须同时传 `start`。窗口按顺序排列，最长 24 小时。缺 `end` 时按当前 UTC 做输入校验，查询执行见各工具。
- **返回对象 `ToolResult`** 包含 `name`、`ok`、`content`、`data`、`error`、`error_type`、`retryable`、`attempt` 和 `max_attempts`。成功进入处理器后的数据由注册器附加来源、采集时间和集群 ID。常见来源为 `live`、`mock` 或 `knowledge`。结果为空、受限或被截断时，判断应按可见范围进行。

[类型约束](/home/buwan/oncall/oncall-python/backend/tools/contracts.py:9) · [工具结果类型](/home/buwan/oncall/oncall-python/backend/core/schemas.py:9) · [注册与实际调用校验](/home/buwan/oncall/oncall-python/backend/tools/registry.py:301) · [Agent 任务目标约束](/home/buwan/oncall/oncall-python/backend/diagnosis/runtime.py:86)

### 工具名称、参数及限制

| 工具名 | 必需参数 | 可选参数及默认值 | 主要返回与限制 |
|---|---|---|---|
| `discover_targets` | `hint: str`，1～120 字符 | `namespace: str`，最长 63。`limit: int = 20`，范围 1～50。`cluster_id` | 按名称、标签或所有者找候选，返回 `candidates`、`ambiguous`、`truncated` 等。省略 namespace 时仅查已授权命名空间，超过 5 个要指定。先查 Pod，无匹配时回查部分工作负载。 |
| `get_resources` | `resource: str`。查命名空间级资源还需 `namespace: str`，最长 63 | `name: str`，最长 253。`selector: str`，最长 300。`fields: str[] = ["metadata","spec","status"]`，从这三个字段取 1～3 项。`limit: int = 50`，范围 1～100。`cluster_id` | 返回 `resources`、`scope`、`truncated`。未指定 `name` 时取一页。集群级资源须有集群权限。下文列了资源枚举。 |
| `get_events` | `namespace: str`，1～63 字符 | `name: str`，最长 253。`uid: str`，最长 80。`limit: int = 50`，范围 1～100。`cluster_id`。`start`、`end` | 读对象最近保留的事件，带原因、消息、对象和时间。一次读取有限页，时间过滤在返回记录上进行。对象名可配合 UID 区分重建实例。 |
| `get_container_logs` | `namespace: str`，1～63 字符。`pod: str`，1～253 字符 | `container: str`，最长 63。`previous: bool = false`。`tail_lines: int = 100`，范围 1～500。`cluster_id`。`start`、`end` | 读取目标容器日志，输出上限 65,536 字节。`previous=true` 对应上一容器实例。先按尾行数和字节数取日志，再在本地按 `end` 过滤。 |
| `query_metrics` | `service: str`，1～120 字符 | `metric: str = "cpu_usage"`。`namespace: str`。`step: int = 60` 秒，范围 15～3600。`cluster_id`。`start`、`end` | 查内置 PromQL 模板，指定 `start` 时查区间，省略时查即时值。最多 1,440 个区间步长。在线查询最多返回 20 条序列，每条最多 1,441 个点。磁盘指标按集群级权限，处理器拒绝为磁盘指标附加 namespace。 |
| `query_prometheus_alerts` | `alert_name: str`，1～120 字符 | `namespace: str`、`service: str`。`state: "firing" 或 "pending"`。`cluster_id` | 查当前 Prometheus 告警，名称不区分大小写。在线实现按给定过滤器取最多 10 条。 |
| `query_logs` | 无必需字段。已认证的线上查询需带已授权的 `namespace` | `topic: str = "application-logs"`。`query: str = "level:ERROR"`，1～300 字符。`namespace: str`、`service: str`、`pod: str`。`limit: int = 20`，范围 1～100。`cluster_id`。`start`、`end` | 返回 `logs`、`scope`、`scoped`。日志提供方必须启用经过验证的范围过滤才能接收对象和时间参数。 |
| `get_available_log_topics` | `{}` | 无 | 返回配置状态及允许的日志主题。 |
| `search_knowledge` | `query: str`，1～300 字符 | `top_k: int = 3`，范围 1～10。`component: str`、`version: str`，各最长 80。`document_type: "runbook"、"case" 或 "reference"` | 返回知识库命中。组件、版本和文档类型会拼进检索文本，返回值标记适用性未核验。 |
| `get_current_time` | `{}` | 无 | 返回 `data.utc`，用于设置排障时间窗。 |
| `run_diagnostic` | `arguments: str[]`，长度 2 或 3。查询 Pod 时还需 `namespace: str` | `target: "cluster"`，默认 `"cluster"`。`program: "kubectl"`，默认 `"kubectl"`。`timeout: int = 10` 秒，范围 1～10。`cluster_id` | 配置启用后可执行 `["top","pods"]` 或 `["top","nodes"]`，可加第三项资源名称。查询节点需要集群级权限。 |

**枚举取值**

- `get_resources.resource` 支持 `pods`、`deployments`、`replicasets`、`statefulsets`、`daemonsets`、`jobs`、`services`、`endpointslices`、`persistentvolumeclaims`、`persistentvolumes`、`nodes`。其中 `nodes` 和 `persistentvolumes` 为集群级。当前白名单里没有 `configmaps`。
- `query_metrics.metric` 支持 `cpu_usage`、`memory_usage`、`disk_usage`、`latency_p99`、`availability`、`error_rate`。在线返回的单位按实现为内存字节、延迟秒、错误请求每秒，其余为百分比。
- `query_logs.topic` 支持 `application-logs`、`system-metrics`、`system-events`。

[Kubernetes 资源与日志](/home/buwan/oncall/oncall-python/backend/tools/kubernetes.py:201) · [Prometheus 查询](/home/buwan/oncall/oncall-python/backend/tools/prometheus.py:76) · [日志主题与范围](/home/buwan/oncall/oncall-python/backend/tools/logs.py:14) · [知识检索](/home/buwan/oncall/oncall-python/backend/tools/knowledge.py:11) · [补充诊断限制](/home/buwan/oncall/oncall-python/backend/execution/__init__.py:11)

### 示例参数

下面每行是一个独立的工具调用。示例中的命名空间及资源名应换成环境里已授权、已确认的目标。

```jsonl
{"name":"discover_targets","arguments":{"namespace":"kubeedge","hint":"datastub-producer","limit":10}}
{"name":"get_resources","arguments":{"resource":"pods","namespace":"kubeedge","name":"producer-example","fields":["metadata","status"],"limit":1}}
{"name":"get_events","arguments":{"namespace":"kubeedge","name":"producer-example","start":"2026-12-16T10:00:00+08:00","end":"2026-12-16T10:10:00+08:00","limit":20}}
{"name":"get_container_logs","arguments":{"namespace":"kubeedge","pod":"producer-example","container":"producer","previous":false,"tail_lines":100}}
{"name":"query_metrics","arguments":{"namespace":"kubeedge","service":"datastub-producer","metric":"cpu_usage","start":"2026-12-16T10:00:00+08:00","end":"2026-12-16T10:10:00+08:00","step":60}}
```

### 兼容的旧只读工具

下面五项仍有注册和处理器，当前工具列表及 LangChain 导出会过滤这些旧名称。直接走兼容注册器时可使用表中的参数。

| 工具名 | 参数 | 说明 |
|---|---|---|
| `list_kubernetes_pods` | 必需 `namespace: str`。可选 `status: str` | `status` 可取 `Pending`、`Running`、`Succeeded`、`Failed`、`Unknown`。输出 Pod 摘要和异常容器提示。 |
| `get_kubernetes_events` | 必需 `namespace: str`。可选 `pod: str` | 读命名空间事件，可按 Pod 名过滤。 |
| `get_kubernetes_pod_logs` | 必需 `namespace: str`、`pod: str`。可选 `tail_lines: int`，默认 100 | 读 Pod 尾部日志，处理器将有效尾行数限制在 1～500。 |
| `list_kubernetes_nodes` | `{}` | 读取节点宽表，需要集群级资源权限。详细节点条件可用 `get_resources`。 |
| `query_internal_docs` | 可选 `query: str`，默认 `"incident response"`。可选 `top_k: int`，默认 3 | 查询文本会校验长度，返回条数限制在 1～10。新版入口为 `search_knowledge`。 |

[旧工具注册](/home/buwan/oncall/oncall-python/backend/tools/registry.py:130) · [公开接口过滤](/home/buwan/oncall/oncall-python/backend/tools/registry.py:310) · [兼容 Kubernetes 实现](/home/buwan/oncall/oncall-python/backend/tools/kubernetes.py:83)

## 三、如何对应论文中的观测和查询成本

- **实例与节点状态**已有 `get_resources`、`get_events` 和 `get_container_logs` 可作线上取证入口。E5 的 `producer`、`consumer`、`node` 将这些类型的事实放到同一业务任务里。
- **业务专用观测**仍需按环境确认线上适配。包括实际客户端请求与会话绑定、目标 WebSocket 样本、DataStub 运行时订阅、已部署配置、以及 Mapper／DMI 同一事件的交接记录。把回放的 `rules`、`ws` 等动作当成业务层观测接口，实际数据源和参数另由采集器定义。研究方案提到的 `lookup_topology_entities` 和 `query_topology` 当前未出现在这份业务后端注册器中。
- **分别记录 Agent 调用和实际执行成本。** E5 的一次查询对应首次读取一个动作键。业务端一个 `discover_targets` 可能查多个命名空间和资源，注册器也可能重试。论文若同时报告线上成本，宜另记一次工具调用实际触发的 API 请求、失败和耗时。模型解释请求另计。

[研究方案中的工具边界](/home/buwan/oncall-paper/业务图谱与SOP协同规划研究方案.md:155) · [Agent 工具执行审计](/home/buwan/oncall/oncall-python/backend/diagnosis/runtime.py:136) · [发现工具的底层查询](/home/buwan/oncall/oncall-python/backend/tools/kubernetes.py:243)
