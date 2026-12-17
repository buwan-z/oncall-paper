# E5 设备实时订阅端到端主实验

[实验协议](PROTOCOL.md) · [实际结果](REPORT.md) · [冻结数据清单](fixtures/manifest.json) · [一线排障用例](../../设备实时订阅历史排障案例分类.md)

实验从使用方报告的「某应用收不到某设备 Topic」开始，让不同策略选择只读检查。输入只有用户可知目标、初始候选关系和工具接口。输出包含故障边界或观测缺口、目标会话、证据 ID 和查询轨迹。独立评分器用原始引用和冻结参考同时判分。

## 重跑冻结结果

在本目录用 Python 3.10 或更新版本运行。下列默认测试路径只读取本地数据。

```bash
python3 -m unittest -v test_e5.py
python3 run.py --output /tmp/e5-replay.json
python3 score.py --runs /tmp/e5-replay.json --output /tmp/e5-score.json
python3 model_run.py --output /tmp/e5-model-preview.json
```

`run.py` 在执行前核对协议、源码、原始捕获和公开材料的 SHA-256。运行只读公开任务、观测库和分组。评分另读 `reference.json`。查询预算为 4、8、12、16，`score.json` 提供各家族和数据来源的明细以及组级配对差。用 `--split development` 可重跑开发子集。

## 可选重跑真实采集与本地模型

```bash
bash build_capture.sh
python3 capture_matrix.py --workers 3
python3 model_run.py --local --output /tmp/e5-qwen-run.json
python3 score.py --runs /tmp/e5-qwen-run.json --output /tmp/e5-qwen-score.json
```

采集仅启用本地已缓存的镜像，WebSocket 绑定回环地址。已有 capture 自动跳过。需要新采集时用 `--output` 指定空目录。新数据加入一版实验时，应先单独归档再生成新的冻结清单。两端使用真实 Producer、Consumer，注册服务和声明配置是隔离夹具。执行中的 Docker 网络及容器均有独立标签。

`--local` 使用本机 Ollama 上缓存的 `qwen3:32b`，通过 `127.0.0.1:11434` 运行 12 个预先冻结的真实模型任务。模型的第一次请求和工具往返保存在结果文件。其余命令只使用标准库及本地回放。正式模型轨迹完成后，可用 `python3 model_recovery.py --input /tmp/e5-qwen-run.json --output /tmp/e5-qwen-recovery.json` 对无有效输出的样本做一次仅作答的敏感性复跑。 [Ollama Chat API](https://docs.ollama.com/api/chat)
