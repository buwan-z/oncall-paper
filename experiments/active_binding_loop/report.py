"""Generate reviewer-facing results and an inspectable closed-loop example."""
from common import ROOT, load


def main():
    score=load(ROOT/'results/score.json');index=load(ROOT/'fixtures/index.json');examples=load(ROOT/'results/examples.json')
    def table(split,budget=8):
        rows=[g for g in score['groups'] if g['settings']['split']==split and g['settings']['budget']==budget and g['settings']['dimension']=='all']
        lines=['| 方法 | 完成任务 | 可确定且正确 | 应未知且确认缺口 | 错误确定 | 总查询 | 补查 |',
               '|---|---:|---:|---:|---:|---:|---:|']
        for g in rows:
            t=g['totals'];lines.append(f"| {g['settings']['method']} | {int(t['completed'])}/{int(t['tasks'])} | "
                f"{int(t['determinate_correct'])}/{int(t['determinate_expected'])} | {int(t['unknown_completed'])}/{int(t['unknown_expected'])} | "
                f"{int(t['wrong_certainty'])} | {int(t['queries'])} | {int(t['repair_queries'])} |")
        return '\n'.join(lines)
    budget_lines=['| 预算 | 固定补查规则完成 | SOP需求闭环完成 | 两者总查询 |','|---:|---:|---:|---:|']
    for budget in (0,1,2,3,4,8):
        c=score['paired'][f'evaluation/{budget}/conditional_rule']
        budget_lines.append(f"| {budget} | {int(c['baseline_completed'])}/{int(c['tasks'])} | "
            f"{int(c['loop_completed'])}/{int(c['tasks'])} | {int(c['baseline_queries_all'])} / {int(c['loop_queries_all'])} |")
    text=f'''# 对象绑定—步骤需求—主动补查闭环验证报告

## 结论

本轮实现并验证了闭环：SOP验收目标提出缺失变量，系统查询客户端实际会话、处理实例和实际生效契约，以合格观测更新调查图，重新绑定后继续步骤。每个补查都保存需求路径、实际请求、接受/拒绝原因、图补丁及重绑前后候选。

闭环可以解决本组充分观测的串联缺口；固定条件补查规则具有相同能力，结果与查询数逐例一致。本实验支持机制可行与适用边界，尚未证明通用需求推导比强规则更优，更不建立独立算法创新。

## 评估组：100个合成机制任务，预算8

{table('evaluation')}

“完成”同时要求标签、最终可观测候选及证据支持正确。UNKNOWN只有在确实探明观测不足、冲突或工具不可用时才计为完成；仅预算不足、静态不执行补查或尚未追踪到最终缺口，不算完成。可确定/应未知分别报告，避免大量未知任务掩盖诊断失败。

## 开发组

{table('development')}

200合成任务来自4类缺口×6种观测条件×2/4候选×相容/违例×2种子，另含完整图对照。开发/评估为同一已知机制的布局变体，不声称外部或未见机制泛化。案例位置随机化，多候选都具有重叠合法生命周期，不能只依赖静态时间筛选消歧。

## 预算变化

{chr(10).join(budget_lines)}

静态图和一次性补查用于机制消融；真正强基线为conditional_rule，允许相同补查、重绑、去重、早停和所有证据能力。通用闭环与其持平应保留，不能将对消融的改善包装成优于强规则。

## 历史捕获的证据边界

{table('historical')}

六项来自run02/run03/run04各自cf-epoch0/1的旧捕获切片。客户端读取器与专用Consumer的关系按harness重建并保留来源；不是新增线上实验。捕获中的mode_at_open为期望模式，未验证Consumer实际缓存生效版本。因此闭环在成功取得会话/Consumer关系后，请求实际版本得到未取得，正确保留UNKNOWN，不继续用声明判断字段违例。

这说明历史材料缺少验证完整确定性验收所需的观测。本轮不会把“工具返回有attestation”的合成假设当成生产采集已可靠。

## 可检查的完整闭环

见[逐步轨迹](WALKTHROUGH.md)：每项缺口对应哪份SOP需求、发送了什么请求、增加了哪些关系/节点、候选如何缩小，以及最终使用的证据引用。`results/examples.json`还包含失败、过期、冲突、错作用域及工具缺失例。

```mermaid
flowchart LR
 A[初始绑定存在缺口] --> B[SOP步骤提出所需变量]
 B --> C[检查补查工具与前置参数]
 C --> D[取得实际观测]
 D --> E{{来源/对象/窗口/版本合格?}}
 E -->|是| F[追加关系与证据引用]
 F --> G[重新绑定并记录候选变化]
 G --> B
 G -->|依赖满足| H[继续SOP并形成证据支持结论]
 E -->|否| I[保留UNKNOWN与具体缺口]
 C -->|能力缺失或预算耗尽| I
```

## 实现和论文意义

- C1得到补查后的业务关系重绑与真实歧义保留；C2的步骤需求反向触发对象/关系补全，形成可追溯的双向闭环。
- SOP改变所需证据时，通用需求推导会改变实际查询；机制测试含去掉契约目标、缺提供者和依赖循环。
- 目标只是受控窗口中的字段验收，不是完整故障根因定位。现阶段原型能处理声明的关系和结构化观测，不处理任意自然语言主张。
- 补查工具仍是本地回放适配器。下一步需要独立采集实际客户端连接、Consumer身份和会话实际采用版本，验证同样闭环是否解决真实调查任务。
- 如要主张方法贡献，还需在新增步骤/关系、缺口组合和多目标条件下，与同能力固定双向补查规则比较维护代价或质量/成本；本次结果不支持预先宣称这些收益。

## 验证产物

`results/test_output.txt`保存机制测试；`results/runs.jsonl.gz`为{score['runs']}次全预算方法执行；`results/details.json`为独立评分；`results/summary.csv`为分组汇总；`results/audit.json`核验完整矩阵、原始响应、冻结哈希、逐行评分和强规则/闭环一致性。所有时间只为本地程序开销，不是线上工具时延或费用。
'''
    (ROOT/'REPORT.md').write_text(text)
    example=next(e for e in examples if e['example_key']==['chained_gaps','sufficient'])
    r=example['result'];lines=['# 串联缺口：可复核的补查闭环','',
        f"案例：`{example['case_id']}`。来源：合成机制验证。初始会话候选数：{len(r['initial_binding']['candidates']['session'])}。",
        '', '目标是核验指定客户端收到的字段；用户没有提供正确会话、Consumer或实际生效版本。',
        '', '| 次序 | SOP需求路径 | 调用 | 图变化 | 重绑结果 |', '|---:|---|---|---|---|']
    rebinds={e['query_index']:e for e in r['trace'] if e['event']=='rebind'}
    for i,c in enumerate(r['calls'],1):
        b=rebinds[i]['after'];patch=c['patch']
        changes=(patch.get('relation','observation')+'; new nodes='+str(len(patch.get('added_nodes',[]))))
        results=', '.join(f"{k}={len(v)}" for k,v in b['candidates'].items())
        lines.append(f"| {i} | {' → '.join(c['need']['path'])} | `{c['request']['tool']}` | {changes} | {results} |")
    lines.extend(['',f"最终状态：**{r['status']}**，查询{r['queries']}次，其中{r['graph_updates']}次追加关系；每次补查后重新绑定。",'',
        '完整对象ID、请求参数和响应见 `results/examples.json` 对应case_id。', '',
        '固定条件规则也可完成相同序列；一次性补查只解除初始会话缺口，不能继续推导后续缺失关系。'])
    (ROOT/'WALKTHROUGH.md').write_text('\n'.join(lines)+'\n')
    print({'report':str(ROOT/'REPORT.md'),'walkthrough_case':example['case_id'],'runs':score['runs']})


if __name__=='__main__':main()
