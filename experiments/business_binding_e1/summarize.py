"""Produce human-readable experimental findings from saved scores, without rerunning methods."""
import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LABELS = {
    'frozen_mvp': '冻结首版', 'constrained_graph': '完整约束图遍历',
    'relational_sql': '同语义SQLite关联', 'graph_without_namespace': '去namespace约束',
    'graph_without_lifecycle': '去生命周期筛选',
}
FAMILY_NAMES = {
    'unique_name': '唯一名称', 'namespace': '同名设备namespace', 'session_window': '旧/新会话窗口',
    'consumer_uid': '同名Consumer精确ID', 'device_id': '设备精确ID',
    'missing_device_edge': '缺Device边', 'missing_consumer_edge': '缺Consumer边',
    'ambiguous_session': '合法会话歧义', 'cross_scope': '跨scope关系',
    'partial_lifecycle': '部分生命周期窗口', 'identity_conflict': '规则/通道/设备身份冲突',
}


def main():
    score = json.loads((ROOT / 'results/score.json').read_text())
    runs = json.loads((ROOT / 'results/runs.json').read_text())
    run_index = {(r['case_id'], r['method']): r for r in runs['results']}
    public = json.loads((ROOT / 'fixtures/public_cases.json').read_text())
    gold = json.loads((ROOT / 'fixtures/gold.json').read_text())
    fields = ['cohort', 'method', 'cases', 'contract_correct', 'resolved_expected', 'resolved_correct',
              'unknown_expected', 'unknown_correct', 'ambiguous_expected', 'ambiguous_correct',
              'unsupported_resolution', 'probe_count', 'wrong_probe_count']
    with (ROOT / 'results/summary.csv').open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for cohort in ('mechanical', 'historical'):
            for method in LABELS:
                group = score['groups'][cohort + '/' + method]
                writer.writerow(dict(cohort=cohort, method=method,
                                     **{k: int(group[k]) for k in fields[2:]}))
    examples = []
    for family in FAMILY_NAMES:
        failure = next((d for d in score['details'] if d['family'] == family
                        and d['method'] == 'frozen_mvp' and not d['contract_correct']), None)
        if failure:
            case = failure['case_id']
            examples.append({'family': family, 'case_id': case, 'task': public[case]['task'],
                             'graph': public[case]['graph'], 'reference': gold[case],
                             'old': run_index[(case, 'frozen_mvp')]['result'],
                             'constrained_graph': run_index[(case, 'constrained_graph')]['result'],
                             'relational_sql': run_index[(case, 'relational_sql')]['result']})
    (ROOT / 'results/failure_examples.json').write_text(json.dumps(examples, ensure_ascii=False, indent=2) + '\n')
    table = ['| 方法 | 机制契约匹配 | 唯一目标绑定正确 | 应未知匹配 | 应歧义匹配 | 无充分依据的唯一绑定 |',
             '|---|---:|---:|---:|---:|---:|']
    for method, label in LABELS.items():
        g = score['groups']['mechanical/' + method]
        table.append(f'| {label} | {int(g["contract_correct"])}/{int(g["cases"])} | '
                     f'{int(g["resolved_correct"])}/{int(g["resolved_expected"])} | '
                     f'{int(g["unknown_correct"])}/{int(g["unknown_expected"])} | '
                     f'{int(g["ambiguous_correct"])}/{int(g["ambiguous_expected"])} | '
                     f'{int(g["unsupported_resolution"])} |')
    family_table = ['| 条件（每类30个生成案例） | 冻结首版 | 完整图 | SQLite | 无namespace | 无生命周期筛选 |',
                    '|---|---:|---:|---:|---:|---:|']
    for family, label in FAMILY_NAMES.items():
        counts = [str(int(score['groups'][f'family/{family}/{method}']['contract_correct'])) + '/30' for method in LABELS]
        family_table.append('| ' + label + ' | ' + ' | '.join(counts) + ' |')
    report = f'''# E1业务对象绑定实验报告

日期：2026-12-01。对应研究点：业务关系约束的SOP实例化。协议在运行前写入[PROTOCOL.md](PROTOCOL.md)。

## 1 实际完成与主要判断

运行330个机械生成案例及9个历史兼容回放，比较5种方法，共{len(runs['results'])}条方法结果；执行了本地身份探针，没有网络或模型请求。全批运行墙钟约{runs['wall_seconds']:.2f}秒，该数值只描述本地小图实验。

**业务约束能改善这组机制条件下的绑定正确性；完整图遍历与同语义SQLite关联完全持平。** 本实验没有证明图方法优于强关系规则，没有测LLM诊断、根因定位或token成本。

旧原型在此前简单案例上能工作，但新条件暴露出过度保守及身份不一致检查不足。改进主要是把名称/ID、候选排除、namespace和会话窗口约束落实完整。它是工程正确性与业务建模证据，不应包装成已经成立的独立算法创新。

## 2 实验边界

330个案例是11类条件×3种布局规模×10个固定种子，全部属于合成开发/机制验证；ID和节点/边顺序随机化，不代表330个独立真实事故。1/4/8为布局规模，跨scope例中包含其他环境的同名对象，最终合法候选数可能更小。

参考答案由部署表与可观测性干预先行写定，再投影成图。方法只接收graph/task，gold和场景名称不参与决策。SQLite从同一图建立节点/边表，使用独立JOIN实现相同约束；它获得与完整图相同的资料与能力。

每个完整绑定包含应用、规则、通道、设备、会话、Consumer和合法查询窗口。候选不唯一返回AMBIGUOUS，缺关系或不相容信息返回UNKNOWN。该契约比旧Graph.ground增加了Consumer端点要求，旧版通过公共适配器补读已有HANDLED_BY边；没有改写首版文件。

只有RESOLVED时执行一次本地身份探针。它读取生成部署记录返回对象ID，不能等同于真实WS交付。查询覆盖与错误确定分别报告，避免把拒答或失败当成省查询。

## 3 机械实验结果

{chr(10).join(table)}

{chr(10).join(family_table)}

完整图与SQLite在339个全部案例上的status、完整候选和窗口均无差异。两个消融仅显示约束的作用，不是故意削弱的主竞争基线。

去namespace后，多候选例保留歧义，无法完成本来可由namespace消歧的20个任务。去生命周期筛选后，过期会话成为额外缺口，阻止本来可以确定的20个任务。二者仍采用相同的保守输出规则，因此未发生任意挑选对象；收益表现为减少不必要的未知/歧义，不是降低已观察到的错误对象查询率。

## 4 具体发现及代码含义

1. **设备精确ID未完整支持。** 旧方法先用设备anchor直接比较规则中的device_name，传入ID时30个例全部无法绑定。新图和SQL先解析精确身份，再核验声明名及实际Device关系。
2. **被排除的候选被当成缺证据。** 在namespace、会话窗口、Consumer精确身份各20个多候选案例中，旧方法把已经明确不匹配的分支补成None，最后形成UNKNOWN。新方法区分“信息缺失”和“已知不匹配”：前者保留缺口，后者排除。
3. **声明与实际图关系不一致。** 30个冲突例中，规则宣称目标设备，但通道/Device身份不相容。旧方法仍给唯一绑定；新图和SQL返回UNKNOWN，要求修复关系或取得进一步观察。

这些发现属于绑定阶段。在冲突例中模拟部署ID仍相同，因此全部方法的“物理对象/窗口错误探针”都是0；旧版多出的30次探针是证据不足情况下的确定操作，不是已证明查到另一物理设备，更不是已证明整个旧诊断系统给错故障结论。

完整图/SQL各执行220次探针，冻结首版160次（含30次无充分依据的唯一绑定），两个消融各200次。旧版更少查询主要源于不能完成绑定，不能称作成本优势。可唯一确定任务的正确绑定分别为220/220、130/220、200/220，已与探针次数一起报告。

可复查的五个最小失败类型样本见[失败样本](results/failure_examples.json)，包含公开图、任务、参考和各方法原始输出。

## 5 历史兼容回放

五种方法在既有9个任务的绑定契约上均9/9：6个完整绑定，3个未知。这里评价绑定，不是原来的内容/重连诊断标签。

M01—M05来自三次旧Docker捕获的相关切片；M08是旧捕获的配置未知合成变体，虽然配置生效未知，业务对象身份仍可绑定。M06/M07的历史客户端重构图没有Consumer实例映射，M09旧集群图没有充分会话/端点观察，所以这三例的完整端点绑定应为UNKNOWN。

历史回放没有新增线上事故，也没有证明改进在生产中的收益；它说明新接口没有破坏已知可绑定范围。参考依赖旧捕获的会话事件、专用Consumer端点及冻结ID映射，属于兼容性检查，独立性弱于重新采集的新部署。

## 6 检查与可复现性

`test_binding.py`的10项检查通过，包含独立于生成器的手工图，以及精确设备ID、会话窗口裁剪、会话打开前拒绝、同名Consumer消歧、缺端点、部分候选缺证据、身份冲突、跨scope和不存在的ID。

其中一个变换检查覆盖42个布局/历史输入，对完整图与SQLite重新分配全部实体ID并打乱节点/边顺序，验证status和候选语义不变。测试由同一实现者编写，不冒充独立审稿或留出数据。

结果及计时保存在[runs.json](results/runs.json)，评分在[score.json](results/score.json)，简表在[summary.csv](results/summary.csv)。所有失败保留。计时包含旧版每次动态加载Python模块、SQLite建库和各自数据准备；分项记录可审计，但不用于宣称图比SQL更快。

## 7 对论文的直接影响

本实验可放在第三章业务约束定义与第六章机制验证之间，说明为何必须区分名称和身份、旧/新会话、缺证据和明确不匹配。

**不能据此写“提出图方法，准确率达到100%并优于现有方法”。** 100%仅为这些预定义机械条件上的契约匹配；强SQL同为100%，这些机制未形成独有增益。

更合适的表述：构建面向设备订阅的业务对象绑定契约，并通过受控机制实验验证作用域、身份与会话条件对正确实例化的作用；图与关系实现结果一致，业务约束作为后续SOP规划的公共基础。

下一项值得做的是证据组织实验：在相同已取得原始证据下，比较通用精简、业务筛选和类型约束对模型解释错误与累计token的影响。要使用新的明确批次预算，不能把本轮离线实验称作已做LLM验证。
'''
    (ROOT / 'REPORT.md').write_text(report)
    print(json.dumps({'report': str(ROOT / 'REPORT.md'), 'failure_types_saved': len(examples),
                      'graph_sql_disagreements': len(score['graph_sql_disagreement_cases'])}))


if __name__ == '__main__':
    main()
