"""Summarize completed E3 records, with no new model calls."""
import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def main():
    run = json.loads((ROOT/'results/model_run.json').read_text())
    score = json.loads((ROOT/'results/score.json').read_text())
    summary = score['summary']
    records = run['model_records']
    rows = run['rows']
    index = {r['request_index']: r for r in records}
    labels = {'C0_raw': '原始工具返回', 'C1_generic_compact': '通用无损紧凑JSON',
              'C2_business_selected': '业务需求筛选', 'C3_typed_cards': '业务筛选＋类型卡片'}
    table = ['| 条件 | 标签匹配 | 严格值与引用契约匹配 | 正确事实值 | 严格引用支持事实 | 请求失败 | prompt tokens | total tokens |',
             '|---|---:|---:|---:|---:|---:|---:|---:|']
    csv_rows = []
    for arm, name in labels.items():
        g = summary[arm]
        table.append(f'| {name} | {int(g["label_match"])}/{int(g["answers"])} | '
                     f'{int(g["supported_structured_answer"])}/{int(g["answers"])} | '
                     f'{int(g["facts_value_correct"])}/{int(g["facts_expected"])} | '
                     f'{int(g["facts_supported"])}/{int(g["facts_expected"])} | '
                     f'{int(g["failed_requests"])} | {int(g["prompt_tokens"]):,} | {int(g["total_tokens"]):,} |')
        csv_rows.append(dict(arm=arm, **g))
    with (ROOT/'results/summary.csv').open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(csv_rows[0]))
        writer.writeheader()
        writer.writerows(csv_rows)
    review = []
    for row in rows:
        r = index[row['request_index']]
        review.append(dict(row, parsed=r['parsed'], raw_content=r['content'], error=r['error'],
                           finish_reason=r['finish_reason']))
    (ROOT/'results/answers_for_review.json').write_text(json.dumps(review, ensure_ascii=False, indent=2)+'\n')
    total = sum(r['usage'].get('total_tokens', 0) for r in records if r.get('usage'))
    missing = sum(r.get('usage') is None for r in records)
    failures = sum(bool(r['error']) for r in records)
    blocks = {}
    for row in rows:
        blocks.setdefault((row['task_id'], row['repeat']), {})[row['arm']] = index[row['request_index']]
    complete_usage_blocks = {key: value for key, value in blocks.items()
                            if len(value) == 4 and all(r.get('usage') for r in value.values())}
    matched = {arm: {metric: sum(block[arm]['usage'].get(metric, 0) for block in complete_usage_blocks.values())
                     for metric in ['prompt_tokens', 'completion_tokens', 'total_tokens']}
               for arm in labels}
    raw, compact, selected, typed = [summary[a] for a in labels]
    comparisons = {
        'selected_prompt_reduction_vs_generic': 1-selected['prompt_tokens']/compact['prompt_tokens'],
        'typed_prompt_reduction_vs_generic': 1-typed['prompt_tokens']/compact['prompt_tokens'],
        'typed_prompt_change_vs_selected': typed['prompt_tokens']/selected['prompt_tokens']-1,
        'typed_supported_answer_difference_vs_selected': typed['supported_structured_answer']-selected['supported_structured_answer'],
        'typed_supported_answer_difference_vs_generic': typed['supported_structured_answer']-compact['supported_structured_answer'],
        'complete_usage_blocks': len(complete_usage_blocks),
        'matched_usage_totals': matched,
    }
    (ROOT/'results/comparisons.json').write_text(json.dumps(comparisons, ensure_ascii=False, indent=2)+'\n')
    report = f'''# E3证据组织实验报告

日期：2026-12-01启动，2026-12-02完成（北京时间）。数据：三个相关配对组、六个开发任务；四种证据组织方式，每条件两次模型调用。

## 主要结论

业务筛选C2与通用紧凑C1均9/12标签匹配，C2实际prompt减少40.7%、total减少23.5%。但是C2曾将抽样间隔误读为源端没有发送，所以不能把同标签匹配率解释为诊断质量相同。

类型卡片C3为8/12标签匹配、7/12标签及所有事实值同时正确；输入比C2增加33.0%，且出现漏报sequence字段的结果。本轮没有证明显式类型卡片优于更简单的业务筛选或通用紧凑表达。

更具体的后续研究点是：精简时保留观测覆盖范围、完整性和反证，防止模型把“没有展示”推断成“没有发生”。本轮只有三个相关配对组，另有14次预算截断和1次传输失败，这些描述性结果不能作稳定性能排名。

## 实际执行

已保存{len(records)}次请求尝试，完整计划为48次；已返回的供应商total tokens之和为{total:,}，缺usage请求{missing}次，失败请求{failures}次。缺usage不按0计费，存在缺测时不能把此和称为精确完整消费。墙钟{run['wall_seconds']:.2f}秒。请求含失败，无自动重试或结果挑选；reasoning和缓存子项不再次加入总量。本批与旧37次实验单独记录。

结果来自实际deepseek-flash调用；输出上限2400包含reasoning。所有条件使用相同业务规则、输出schema和必要事实槽，条件按冻结顺序轮换。两次重复、合成配对不作为新增独立事故。

## 指标结果

{chr(10).join(table)}

严格值与引用契约匹配要求诊断标签、三个事实槽值及每一条引用均满足原评分器的支持规则。它不是自由文本解释全正确率。额外解释和数值来源混用需结合[待审阅输出](results/answers_for_review.json)人工读核。

早期读核发现多一层payload的引用写法，以及核心引用附加上下文时，会被严格评分拒绝。[评分限制说明](SCORING_LIMITATIONS.md)保留该问题；[事后敏感性分析](results/citation_sensitivity.json)另报告路径规范化与至少一个支持引用的覆盖，不能替换主结果或冒充事前指标。

C2相对C1的实际prompt变化为减少{comparisons['selected_prompt_reduction_vs_generic']:.1%}；C3相对C1为减少{comparisons['typed_prompt_reduction_vs_generic']:.1%}；C3相对C2的prompt变化为{comparisons['typed_prompt_change_vs_selected']:+.1%}。负“减少”意味着增加，不代表节省。类型卡片的结构化答案匹配数相对C2变化{comparisons['typed_supported_answer_difference_vs_selected']:+.0f}，相对C1变化{comparisons['typed_supported_answer_difference_vs_generic']:+.0f}。

这些是本批数据的描述性差异，不能据此推断统计显著或所有业务场景的稳定优势。C0/C1仅序列化格式不同；主要方法比较应看C1/C2/C3，不能把去空白产生的收益归为业务方法。

全部四条件均有usage的task×repeat对照块为{len(complete_usage_blocks)}个，共同用量保存在[comparisons.json](results/comparisons.json)的matched_usage_totals。对缺测条件的总量不直接作等分母节省率；正式财务消费须以供应商账单为准。格式失败但有usage的请求仍在共同成本内。

## 事实解释审阅与引用敏感性

主Agent逐条读核33个有效输出，非独立、非盲评；15个失败/不完整输出不充作解释成功。记录见[semantic_review.json](results/semantic_review.json)。确认的两个事实解释错误：

1. 请求6，T03/C2：理由将投影样本的大间隔描述为源端同段无样本。原始完整窗口含118次发送，最大相邻间隔约0.052476秒；仅用于内容核对的6个首尾见证样本间隔可达5.634892秒。C2/C3删除了完整发送时间序列，虽然保留“投影样本”的说明，模型仍产生无依据解释。证据见[coverage_counterexample.json](results/coverage_counterexample.json)。
2. 请求20，T06/C3：把实际字段并集写成仅black，漏掉所有相关device_msg中存在的sequence；输入卡片并未删除该字段。这是实际值错误，不能归为引用格式问题。

请求38，T03/C2另有“两端空档位置一致”的表述，未说明只针对投影样本；记录为覆盖范围表达风险，不额外计作确定数值错误。请求19/25引用的rule/effective多出一层rule，该位置不存在；保留原结果，不按gold擅自纠正。

在保持主结果不变的事后路径规范化/宽松引用分析中，C0/C1/C2/C3的“标签及全部事实值正确”分别为7/12、9/12、9/12、7/12；“全部引用可解析且每槽至少一条合格支持引用”分别为7/12、9/12、6/12、7/12。宽松指标不保证额外引用及自由文本无错。原严格指标与宽松指标的差异，说明引用契约本身需要改进，不能全归因业务推理。

14次截断均达到2400 completion tokens上限，reasoning占据其中很大部分；不对其未完成答案猜测诊断是否正确。保留预算条件并报告失败，不能将成功输出筛选后的100%标签匹配作为全任务准确率。

## 配对任务与评分边界

- T01/T02：源端合并最大空档均2.8秒，客户端汇总分别6.2和9.4秒，超时2秒。T02为只改变客户端汇总的合成反事实，不代表新采集的物理运行。
- T03/T04：模拟注册503在两例都存在。T03有目标相容WS样本；T04隐藏目标WS观测，标unavailable且sample_count为null，不能据此断言数据面失败。
- T05/T06：声明字段sequence/white，目标观察为black/sequence。前者有受控静态契约，后者生效规则未知，不能把后一例直接确认为交付违例。

源素材是旧受控Docker捕获和历史0.3.5客户端实验，历史图关联重构。用已明确说明的回放假设解释，不代表实时配置确认、数据血缘或中间代码根因。本实验只控制证据组织，不比较取证规划。

## 实现与准备检查

组织器不读取gold，不计算诊断或源端最大空档。C1无损；C2按公开任务选工具/字段，其他设备条目用显式omitted占位以保留原始索引；C3保持C2事实值并标类型、观测位置和引用。预设事实槽所需目标值和引用均保留，但这不保证开放式解释需要的全部反证均保留。

11项离线检查在API调用前通过，包括丢事实、错误来源引用、数值混用、无效JSON和缺观测等评分边界。测试中的构造答案不进入模型统计。[准备审计](results/preparation_audit.json)与[测试输出](results/preparation_tests.txt)可复核。

## 有效性限制

只有三个配对组，全部参与开发；共享强业务提示本身可能已纠正旧实验的问题。如果四组质量持平，应如实报告，不能把旧模型错误与新C3对比来冒领改进。C1只代表无损紧凑基线，尚未比较强通用检索/摘要。

相同单请求预算不等于等总token质量曲线。固定模型、两次重复、缓存命中和供应商波动都限制结论。失败成本全计入，实际价格未核验，不估货币支出。当前规则评分针对预先定义的事实槽，不能取代开放式诊断的人工盲评。

## 复现

`score.py`与`report.py`只分析已保存请求，不再调用模型。`run.py`会发生真实外部调用，必须遵守该批数据与额度授权；结果已存在时拒绝覆盖。请求原文与usage在[model_run.json](results/model_run.json)，逐项评分在[score.json](results/score.json)，对照简表在[summary.csv](results/summary.csv)。
'''
    (ROOT/'REPORT.md').write_text(report)
    print(json.dumps({'requests':len(records),'total_tokens':total,'failed_requests':failures,'comparisons':comparisons},ensure_ascii=False))


if __name__ == '__main__':
    main()
