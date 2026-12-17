# 设备订阅排障的 F01–F17 方法对照

本实验比较文字 Runbook、本地 Qwen、可执行规则和证据驱动的精简规划。核心问题是哪些检查有机会改变当前诊断，哪些结论必须先满足运行时绑定及观测资格。

## 数据

- F01、F02、F03、F05、F09、F13 通过原 E5 harness 新启动隔离网络采集成对故障和正常记录。数据链路经过实际 Producer、ZeroMQ 和 Consumer，输入端是本地 gRPC 测试发送器。注册与部署声明由 harness 提供。F03 记录声明和运行规则不一致，F13 记录 Docker 进程停止。
- F11、F12、F16 使用新增隔离采集。F11 的错误路径返回 HTTP 404，同实例有效路径通过握手。F12 在同一目标样本上执行模拟展示适配器，错误字段映射产生缺失，WebSocket 同时确实收到样本。F16 停止测试 Consumer 后连接被拒，另启实例的正常条件接收成功。
- F04 提取历史 run02、run03 实际 WebSocket 样本，以历史静态字段规则比对。结论范围限于内容违例。
- F06、F07、F08、F10、F14、F15、F17 用结构化故障夹具回放。各家族有故障、正常和观测不足三个任务。观测不足由故障记录有意移除或降级一项观测产生。共 51 条任务。
- 运行时只读取公开任务、观察库和工具接口。评分独立读取逐题参考，核对预期结论、实际会话、工具轨迹、引用和观测覆盖。模型看到业务文档及工具事实，公开输入省略场景编号、来源和干预标签。
- 独立复核读取 E5 先前采集的六类场景，各三组不同布局，共 18 次隔离采集。每组分别评估故障、正常和缺观测，用于检验已知机制在其他采集上的复现。

## 运行与核对

需要重新采集时，从本目录执行 bash capture.sh，再运行冻结脚本。已有采集文件会跳过。可给 capture.sh 传入另一个目录保存独立一轮采集。构建使用本机缓存的 Go 工具链和镜像。

    cd experiments/runbook_comparison
    python cases.py
    python run.py offline --output results/offline.json
    python score.py --runs results/offline.json --output results/offline_score.json
    python confirm.py
    python analysis.py

本地模型使用 Ollama 缓存的 qwen3:32b（Q4_K_M），温度 0，seed 3817，关闭思考，上下文 12288，附结构化 JSON 协议。两分片可在同一默认端口顺序重跑。本轮使用两张 GPU，在两个回环端口并行执行，调用形态和评分相同。已完成的任务按分片检查点跳过。从头复跑时为输出指定新的文件名。

    python run.py model --workers 2 --port 11434 --selection fixtures/model_sample_gpu0.json --output results/qwen_gpu0.json
    python run.py model --workers 2 --port 11434 --selection fixtures/model_sample_gpu1.json --output results/qwen_gpu1.json
    python finish.py --require-complete
    python analysis.py --model results/qwen_complete.json
    python score.py --runs results/offline.json results/qwen_complete.json results/checked_qwen.json --output results/all_scores.json

模型子集包含 17 条故障和预先选出的 12 条正常或观测不足任务。每条最多 8 次工具查询。文字 Runbook 方案使用原文业务说明自行取证，在结束时有独立的最终作答请求。只选一步的方案在首个存在多个合法查询的选择点请求一次建议，继续由程序评判。原始包与紧凑包使用同一程序取证轨迹与同一 Runbook 提示，分别交给 Qwen 判读。已完成分片保留逐请求记录。早期中断时未完成的请求不计入已保存请求统计，运行计时不可据此做速度排名。

## 计费与解释

- 每个首次底层查询计一次，失败和不可用也计。模型请求、token 和缺用量单列，查错对象由实际请求观测及执行先后核对。
- 确定正确要求标签、会话及全部引用均符合范围。未知任务要求确实查询到不足的观测，并给出对应缺口。预算耗尽不能冒充已辨明证据缺口。
- broad 在同一个简化执行器中模拟按候选缺口和共享程度排序。实验属于机制消融。EoG 原算法包含节点语义判断和邻居传播，表中的局部排序不代表原版 EoG。
- 归因核验在已有查询轨迹上重放。程序有足够证据时使用核验结果，无法核实则标记为待补查。额外模型请求数为零。复用调用成本会出现在该方法自己的对照行，整批调用合计只计原始模型运行。
- 最小证据数量用事后已知的正确结论计算。证据集之外的查询也可能用于排除其他解释，不能直接按“应该删除”计算。

### 引用协议补充对照

在看到模型漏引现象后，选 F01、F02、F03、F04、F11、F12 做事后敏感性对照。同一条精简程序取证轨迹、同一份紧凑证据额外输入全部通用结论条件。输出允许引用已查询且具基本资格的记录 ID，并明确要求同时引入实际请求、目标会话和决定结论的观测。该补充条件同时改变了业务提示和引用约束，用于检验强化协议后的判读表现。

    python citation_sensitivity.py
    python score.py --runs results/citation_sensitivity.json --output results/citation_sensitivity_score.json
