"""Human-readable findings from saved execution and paired scores."""
import csv

from adapter import ROOT
from common import load


def main():
    score=load(ROOT/'results/score.json');search=load(ROOT/'results/search_final.json')
    groups=score['groups']
    def select(study='main',library=16,budget=64):
        return [g for g in groups if g['settings']['study']==study and g['settings']['library']==library
                and g['settings']['budget']==budget and g['settings']['dimension']=='all']
    def table(rows):
        out=['| 方法 | 整任务正确 | 查询总数 | 人工权重成本 | 错误确定 | 本地执行秒数 |','|---|---:|---:|---:|---:|---:|']
        for g in rows:
            t=g['totals'];out.append(f"| {g['settings']['method']} | {int(t['tasks_correct'])}/{int(t['runs'])} | "
               f"{int(t['queries'])} | {int(t['relative_cost'])} | {int(t['wrong_certainty'])} | {t['offline_execution_seconds']:.2f} |")
        return '\n'.join(out)
    key='main/16/64/tuned_conditional';pair=score['paired'][key]
    saving=(pair['baseline_queries_all']-pair['candidate_queries_all'])/pair['baseline_queries_all']
    headline=(f"16份SOP、64预算：增强条件规则{int(pair['baseline_queries_all'])}次查询，"
        f"两步成本前瞻{int(pair['candidate_queries_all'])}次，变化为节省{saving:.2%}；"
        f"任务正确数分别{int(pair['baseline_correct'])}/{int(pair['tasks'])}与{int(pair['candidate_correct'])}/{int(pair['tasks'])}。")
    pair_rows=['| 研究 / SOP / 预算 | 对照 | 规则正确 / 候选正确 | 同时成功任务 | 同时成功查询：规则 / 候选 | 候选更少 / 更多任务 |',
        '|---|---|---:|---:|---:|---:|']
    for key,g in score['paired'].items():
        if 'tuned_conditional' not in key:continue
        pair_rows.append(f"| {'/'.join(key.split('/')[:-1])} | tuned_conditional | "
            f"{int(g['baseline_correct'])} / {int(g['candidate_correct'])} | {int(g.get('both_successful',0))} | "
            f"{int(g.get('baseline_queries_both',0))} / {int(g.get('candidate_queries_both',0))} | "
            f"{int(g.get('candidate_wins',0))} / {int(g.get('candidate_losses',0))} |")
    text=f'''# 超过规则基线的方法搜索：结果与边界

## 结论

{headline}

这里“超过”只指具体规则策略与这批结构化合成回放上的查询指标。成本前瞻是已有rollout/诊断决策树思想的业务适配，不是新发明的通用算法。小幅改善不等于已经形成足够论文创新，更不能推出超过任意规则程序。

## 找到的候选机制

原调度按当前能服务多少目标/成本打分；证据组合策略改为看一个结论还缺哪组证据，并去掉跨SOP重复计分。进一步的cost_rollout从开发记录建立经验模型：只用当前已返回观测筛选相容历史世界，预测每个合法查询的可能结果，再前瞻两步，以增强条件规则作后续策略估计，选择预期剩余查询较少的动作。

预测只影响取证顺序，不能提供最终答案。所有输出继续经过原冻结证据解释器及独立支持评分。未知前缀退回冻结规则，不根据先验直接猜结论。主目标是底层请求数量，辅助报告人工权重成本；没有把模型CPU计算当成免费远程收益。

## 基线确实被增强

在48个开发代表任务上搜索了{search['baseline_orders_searched']}种排序（包括64种固定种子的随机排序、人工排序及相邻交换改进），分别选出固定与条件规则。正式比较前又按8/16/24份库各自选择开发组表现最好的排序。条件规则允许根据已观察重连直接补源时间轴，以及根据503优先补齐内容证据；共享、早停、工具与判定规则全部相同。

证据组合参数与前瞻深度仅在开发组选择，模型使用相同开发观测，没有访问评估组未调用的返回。开发搜索、完整候选排序及每代表任务成本见results/search_final.json；所选参数与源码哈希在首次评估前写入EVALUATION_FREEZE.json。

## 主比较：16份 SOP、64预算

{table(select())}

执行秒数含实际规划及回放开销，不能代表真实RPC时间。成本前瞻需要额外CPU和模型准备；即使减少查询，也可能在廉价本地工具上不划算。是否提高端到端效率需要真实工具时延测量。

## 排除历史机制后的先验压力测试

从经验模型中删除当前评估机制的全部开发样本，规则排序也只用其他机制重新选择；二步深度固定。该压力测试只检验先验迁移，领域支持语义仍包含该机制，不是未知故障发现或严格外部泛化。

{table(select('leave_family_out_prior'))}

## 同任务配对与低预算

{chr(10).join(pair_rows)}

全部任务成本和两者均成功任务成本分开报告。预算8下若正确数不同，不能只比较查询总数。收益不稳定、反向案例、无相容先验时的fallback均保留；明细见results/evaluation.jsonl.gz及results/score.json。

## 与创新性的关系

此结果至多支持继续研究“证据支持条件驱动的成本敏感取证”。需要进一步区别于经典随机函数求值、rollout、主动诊断与已有图调查方法。现有一般原理已有文献，不能把换名或重新实现包装成独立算法创新。

更有辨别力的下一步：在真实隔离采集或独立任务中，加入不同目标故障位置、多异构会话、工具时延差异、配置实际生效变化及观测缺失；与同样具备缓存/失效/分支的规则基线比较同质量累计成本。若增强规则继续抹平收益，应如实收敛贡献，而不是改弱基线。

## 数据与实现限制

- 复用已公开的E2数据，是事后方法探索，不能重新称为盲测。没有新增真实事故、LLM或Docker调用。
- 288个生成任务不等于288独立事故；局部干预主要落在首个目标，当前先验可能利用这种固定结构。
- 经验模型按单共享会话任务规范化对象与动作，不能直接外推至多异构会话；新证据的分布偏移会使成本优势消失。
- 原E2执行器只读：适配器仅注入合法动作索引选择，接口不暴露当前测试后端或gold。预测世界仅来自开发组。
- 结果、负例、搜索费用和退回规则次数均保留。不声明最优性、近似比或对任意分布的改进保证。

阅读入口：[实验说明](README.md)、[研究来源](SOURCES.md)、[协议](PROTOCOL.md)、[完整配对评分](results/score.json)。
'''
    (ROOT/'REPORT.md').write_text(text)
    with (ROOT/'results/summary.csv').open('w',newline='') as stream:
        names=list(groups[0]['settings'])+list(groups[0]['totals'])
        writer=csv.DictWriter(stream,fieldnames=names);writer.writeheader()
        for g in groups:writer.writerow(dict(g['settings'],**g['totals']))
    print(headline)


if __name__=='__main__':main()
