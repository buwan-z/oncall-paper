# 设备发布订阅链路：交付语义最小先导

本目录是新选题的独立先导，不替换根目录原开题报告。日期：2026-11-29（Asia/Shanghai）。

- [实际实验报告](REPORT.md)：原镜像真实隔离链路、名称对照、重复运行、失败及限制。
- [论文表述与七章大纲](PAPER_DRAFT.md)：区分已证实内容和拟研究贡献。
- [独立审查](REVIEW.md)：另一agent只读复核及纠正记录。
- [冻结协议](PROTOCOL.md)：先导问题、判定边界、事前前缀假设。
- [原始计数汇总](results/run_summary.json)、[清理核查](results/docker_cleanup.json)。

当前结论：真实链路可运行，app_id前缀组合的字段不符在原镜像复现并重复；非前缀名称对照未观察到同类字段不符。两种同语义判定实现持平，不能据此声称算法优越、自动发现或通用故障定位成立。

## 文件

`live.go`是新写的隔离捕获器；`analyze.py`是独立Python参考判定器；`reference_rules.py`是同语义强参数化规则；`make_fixtures.py`写出人工构造的边界输入和分离gold；`score.py`独占读取gold；`summarize.py`从原始捕获提取计数。

`captures/run01`为Unix socket路径过长导致的夹具失败；全部保留，不计业务结果。`run02`为a/ab前缀，`run03`为left/right名称对照，`run04`为新版harness下a/ab重复。各成功运行保留其`harness.go`源码快照；run01未保存旧源码/二进制，不能精确重建旧失败程序。所有捕获均来自新建独立Docker网络，未访问线上Kubernetes。物理设备、Mapper、DMI不在实验边界。

## 重算结果（仅Python标准库，无Docker）

从本目录执行：

```bash
python3 analyze.py --capture captures/run02 --output results/run02_predictions.json
python3 analyze.py --capture captures/run03 --output results/run03_predictions.json
python3 analyze.py --capture captures/run04 --output results/run04_predictions.json
python3 analyze.py --cases fixtures/public_cases.json --output results/synthetic_predictions.json
python3 score.py --predictions results/synthetic_predictions.json --gold fixtures/gold.json --output results/synthetic_score.json
python3 summarize.py
```

这会重写可派生分析结果，不修改原始捕获。`results/*_public_cases.json`是分析时展开的公共输入，checker函数仅接收contract、source_ledger和observations，不接收场景名、注入标记或gold。`fixtures/v1`、`v2`及对应旧评分保留开发时的16/17例版本；最终18例增加未来输入、换行字段名两个审查回归点，全部是合成边界自检。

## 重新执行真实隔离链路

需要本机Docker权限、已有三个缓存镜像及Go模块缓存。只使用本地镜像，不拉取、不推送。工具链镜像`datastub036-go-toolchain:latest`，Producer与Consumer镜像名见`build.sh`/`live.go`。源码包默认路径为`/home/buwan/JN-problem/mapper多通道问题/DataStub_v0.3.6辅助资料/source/datastub-0.3.6-source.tar.gz`。`bash build.sh /path/to/archive.tar.gz`可指定其他归档。构建容器断网、2 CPU/1GiB/256 pids；模块缓存只读，输出只在本目录build。

```bash
bash build.sh
./build/deliverypilot -output "$PWD/captures/new-prefix-run"
./build/deliverypilot -output "$PWD/captures/new-nonprefix-run" -first-app left -second-app right
```

必须从本目录运行，Unix socket使用短相对路径拨号。不要复用已有capture目录。每次约21秒，两个运行容器各0.5 CPU/256MiB/128 pids；单活跃源约20Hz，合并阶段约100Hz持续1秒；WS只绑定127.0.0.1。注册中心是隔离受控HTTP模拟器，不含生产凭据；为容器访问其测试接口，在宿主随机端口监听。本轮已核查测试容器/网络无残留。正常返回及panic会defer清理；信号强制终止场景尚未验证。

## 核心边界

不把有限时间静默、missing、合法合并或缓存期间注册中心503当成交付故障。不要求逐条可靠送达、历史补发或末条最终送达。只检验已观察样本的身份、模式、字段及输入内容相容性；源样本必须在观察前已经发起发送，但发送不等于处理。没有聚合器处理序列，不验证latest顺序。新连接cf-epoch1的控制面期望不能证明实际缓存生效版本，故保留UNKNOWN。每个设备/Topic分别判定，nf中d0通过不能覆盖d1。
