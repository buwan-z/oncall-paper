"""Render saved scores only: Markdown report and a standalone offline dashboard."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from common import ROOT, load, dump


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--score', type=Path, default=ROOT/'results/evaluation_score.json')
    args = parser.parse_args()
    score = load(args.score)
    all_groups = [g for g in score['groups'] if g['settings']['dimension'] == 'all']

    def table(groups):
        lines = ['| 方法 | 整任务正确 | 逐目标正确 | 错误确定 | 平均查询 | 预算耗尽 |',
                 '|---|---:|---:|---:|---:|---:|']
        for g in groups:
            t, s = g['totals'], g['settings']
            lines.append(f"| {s['method']} | {int(t['tasks_correct'])}/{int(t['runs'])} | "
                         f"{int(t['targets_correct'])}/{int(t['targets'])} | {int(t['wrong_certainty'])} | "
                         f"{t['queries']/t['runs']:.2f} | {int(t['budget_exhausted'])} |")
        return '\n'.join(lines)

    wide = [g for g in all_groups if g['settings']['library'] == 16 and g['settings']['budget'] == 64]
    main_groups = [g for g in wide if g['settings']['method'] in ('full_sop', 'rule_graph', 'rule_sql', 'adaptive')]
    components = [g for g in wide if g['settings']['method'] not in ('full_sop', 'rule_graph', 'rule_sql')]
    growth_lines = ['| 方法 / 预算 | 配对任务 | 24−8 查询总变化 | 整任务正确数变化 |', '|---|---:|---:|---:|']
    for key, g in score['catalog_growth_paired'].items():
        growth_lines.append(f"| {key} | {int(g['paired_tasks'])} | {g['query_delta_24_minus_8']:+.0f} | {g['correct_delta_24_minus_8']:+.0f} |")
    pair_lines = ['| SOP / 预算 | 两者均成功任务 | 规则查询 / 协同查询（均成功） | 全部任务查询：规则 / 协同 |', '|---|---:|---:|---:|']
    for key, g in score['adaptive_vs_rule_paired'].items():
        pair_lines.append(f"| {key} | {int(g.get('both_successful_tasks', 0))} | "
                          f"{int(g.get('rule_queries_both_successful', 0))} / {int(g.get('adaptive_queries_both_successful', 0))} | "
                          f"{int(g['rule_queries_all'])} / {int(g['adaptive_queries_all'])} |")
    rule = next(g['totals'] for g in main_groups if g['settings']['method'] == 'rule_graph')
    adaptive = next(g['totals'] for g in main_groups if g['settings']['method'] == 'adaptive')
    equal_quality = rule['targets_correct'] == adaptive['targets_correct'] and rule['tasks_correct'] == adaptive['tasks_correct']
    delta = adaptive['queries']-rule['queries']
    headline = (f"16份SOP、64次查询预算下，规则与协同的任务正确数分别为{int(rule['tasks_correct'])}、"
                f"{int(adaptive['tasks_correct'])}；协同减规则的查询总变化为{delta:+.0f}。"
                + ('本设置质量计数相同。' if equal_quality else '质量不同，不能只按查询数量排名。'))
    text = f'''# SOP 扩容与复杂任务离线实验报告

## 结论

{headline}

本批是控制变量明确的合成机制实验，不是新真实链路实验。是否产生额外收益，以以下强规则配对结果为准；组件关闭后的下降不能独自证明算法创新。

## 数据与冻结

- 共288个部署任务：8类机制×1/4/8候选×1/2/4目标×4布局。开发、评估各144任务、336个目标；异常与正常对照在两组内平衡。
- 本报告读取 `{args.score.name}`，含{score['rows']}条方法执行。主矩阵为3种库规模×3档预算×4方法；3个组件对照仅在16份SOP、64预算运行。
- 24份人工结构化流程属于8类核心调查目标及16种专门适用条件，不等于24个独立故障机制。48份最小适用/排除例检验条件，不算新增事故或额外诊断成功。
- 所有方法收到同一公开任务、图事实、工具与证据判定规则；没有给方法传入family、干预开关或gold。FREEZE.json锁定协议、源码、SOP及数据；先开发检查，后冻结评估。
- 历史run03仅供接口与示例溯源，288个部署、版本、事件与故障干预均明确标记synthetic。旧实验192个原文件另存哈希核对。

## 主对照：16份 SOP、64预算

{table(main_groups)}

正确要求参考标签、绑定及独立证据支持检查全部通过。OBSERVED_PASS只表示受控窗口及所列调查目标内的检查相容；发现异常模式不等于证明排他的物理或代码根因。

## 组件对照

{table(components)}

关闭绑定约束仍保留工具作用域边界，遇到多候选返回AMBIGUOUS，不任取第一个；因此可能少查询但未完成任务。关闭SOP是通用成本顺序调度的组件对照，同时改变流程约束及调度组织，不冒充单一机制因果消融。

关闭共享时，各SOP/目标独立收集证据，重复底层请求全部计数。64预算下的失败不算节省；机制测试另用256预算验证共享关闭后仍可得到相同结论，256预算不混入预定主曲线。

## 协同与强规则配对

{chr(10).join(pair_lines)}

同时保留所有任务成本和两者均成功任务成本，避免把失败早退算作效率优势。8/24/64预算按实际底层模拟调用计数，不按SOP步骤数计费。权重成本为session/rule等1，source/ws/stream为2；等权查询次数是主要成本指标。

## SOP 数量的独立影响

{chr(10).join(growth_lines)}

24−8使用同一个任务、预算和方法配对。若查询曲线平坦，说明这批新增流程可以被已有条件或共享证据处理，不能声称扩大数量自然产生算法增益。专门流程与核心流程复用证据路径，这项扫描检验相关流程数量，不代表广泛自然语言手册检索。

## 产物与复现

- `results/curves.html`：完全离线的交互曲线，可选择SOP数量、查询预算、候选或共享目标维度。无需网络或第三方前端依赖。
- `results/evaluation_summary.csv`、`evaluation_score.json`：完整分组数据与配对结果。
- `results/evaluation_details.jsonl.gz`：逐目标评分；`evaluation_failures.json`：保留低预算、歧义与组件关闭的失败例。
- `results/evaluation.jsonl.gz`：每次请求、返回、归属步骤、引用、成本和选择轨迹，可按case_id回查公开输入。
- `results/evaluation_audit.json`：冻结、旧文件、完整矩阵、图/SQL一致性和工具记账审计。

## 解释边界

评估布局与开发布局使用同一生成器和已知机制，没有独立事故或未知机制泛化证据。候选消歧主要依赖静态业务关系、namespace与生命周期约束，尚未检验在线补查或动态扩图。图与SQL共享事实和语义；持平时不宣称图表示独有优势。

本轮未调用模型，不测token、模型解释或货币成本。返回字节是模拟响应序列化大小；执行秒数仅为本地Python运行测量，不代表服务时延。程序使用同一公开领域校验语义，结论范围限定为规划与取证机制；独立支持检查也只覆盖预定义结构化主张。
'''
    (ROOT/'REPORT.md').write_text(text)
    dashboard(score)
    dump(ROOT/'results/report_findings.json', {'headline': headline, 'same_quality_count_at_16_64': equal_quality,
         'adaptive_minus_rule_queries_at_16_64': delta, 'main_16_64': main_groups,
         'scope': 'synthetic mechanism benchmark; no model, production, root-cause or generalization claim'})
    print(json.dumps({'report': str(ROOT/'REPORT.md'), 'headline': headline}, ensure_ascii=False))


def dashboard(score):
    # Standalone artifact, intentionally no CDN or dependency on a local web server.
    data = json.dumps(score['groups'], ensure_ascii=False).replace('</', '<\\/')
    page = '''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>SOP 扩容离线实验</title><style>body{font:15px system-ui,sans-serif;margin:28px auto;max-width:1180px;padding:0 16px;color:#193044;background:#f8fafc}h1{font-size:26px}select{padding:8px;margin:6px;border:1px solid #abc;border-radius:6px}svg{background:white;border:1px solid #dce3ea;border-radius:10px;width:100%;height:auto}#charts{display:grid;grid-template-columns:repeat(auto-fit,minmax(420px,1fr));gap:18px}table{border-collapse:collapse;background:white;width:100%;margin-top:18px}td,th{border:1px solid #dae2ea;padding:8px;text-align:right}td:first-child,th:first-child{text-align:left}.note{color:#526879;line-height:1.7}.legend{display:flex;gap:16px;flex-wrap:wrap;margin:14px 0}.swatch{display:inline-block;width:12px;height:12px;margin-right:6px}</style>
<h1>SOP 数量、候选对象与共享目标：离线对照</h1><p class="note">合成机制任务；评估组144任务、336目标。主曲线按底层模拟查询计数。错误或预算耗尽的运行也计入成本；不能将低质量下的低成本称为优势。可将鼠标移到曲线点查看数值。</p>
<label>横轴 <select id="axis"><option value="library">SOP 数量</option><option value="budget">查询预算</option><option value="candidates">候选对象数</option><option value="targets">目标设备数</option></select></label>
<label>SOP <select id="library"><option>8</option><option selected>16</option><option>24</option></select></label>
<label>预算 <select id="budget"><option>8</option><option>24</option><option selected>64</option></select></label>
<div class="legend" id="legend"></div><div id="charts"></div><div id="table"></div>
<p class="note">完整原始轨迹和CSV位于同目录。图中的时延或字节不能代表真实服务性能；本批无模型调用。蓝图与SQL结果应一致，图表线条可能重叠。</p>
<script>const DATA=__DATA__;
const METHODS=['full_sop','rule_graph','rule_sql','adaptive'];const COLORS=['#64748b','#2563eb','#d97706','#059669'];
const el=id=>document.getElementById(id);el('legend').innerHTML=METHODS.map((m,i)=>'<span><i class="swatch" style="background:'+COLORS[i]+'"></i>'+m+'</span>').join('');
function chart(rows,metric,title,unit,maxY){const axis=el('axis').value;const xs=[...new Set(rows.map(r=>Number(axis==='library'||axis==='budget'?r.settings[axis]:r.settings.dimension_value)))].sort((a,b)=>a-b);
const values=rows.map(r=>metric(r.totals));const ymax=maxY||Math.max(1,...values)*1.12;const x=v=>60+(xs.length<2?200:420*(xs.indexOf(v)/(xs.length-1)));const y=v=>250-205*v/ymax;
let svg='<svg viewBox="0 0 520 310" role="img" aria-label="'+title+'"><text x="24" y="28" font-size="16">'+title+' ('+unit+')</text>';
for(let i=0;i<=4;i++){let v=ymax*i/4;svg+='<path d="M60 '+y(v)+'H485" stroke="#e2e8f0"/><text x="7" y="'+(y(v)+4)+'" font-size="11">'+v.toFixed(maxY?0:1)+'</text>';}
xs.forEach(v=>{svg+='<text x="'+x(v)+'" y="277" text-anchor="middle" font-size="12">'+v+'</text>';});
METHODS.forEach((m,i)=>{const rs=rows.filter(r=>r.settings.method===m).sort((a,b)=>Number(axis==='library'||axis==='budget'?a.settings[axis]:a.settings.dimension_value)-Number(axis==='library'||axis==='budget'?b.settings[axis]:b.settings.dimension_value));
const points=rs.map(r=>{const xv=Number(axis==='library'||axis==='budget'?r.settings[axis]:r.settings.dimension_value);return[x(xv),y(metric(r.totals)),metric(r.totals),xv];});
svg+='<polyline fill="none" stroke="'+COLORS[i]+'" stroke-width="2" points="'+points.map(p=>p[0]+','+p[1]).join(' ')+'"/>';points.forEach(p=>{svg+='<circle cx="'+p[0]+'" cy="'+p[1]+'" r="4" fill="'+COLORS[i]+'"><title>'+m+' / '+p[3]+': '+p[2].toFixed(2)+'</title></circle>';});});return svg+'</svg>';}
function update(){const axis=el('axis').value,L=Number(el('library').value),B=Number(el('budget').value);el('library').disabled=axis==='library';el('budget').disabled=axis==='budget';
const rows=DATA.filter(r=>METHODS.includes(r.settings.method)&&(axis==='library'?r.settings.dimension==='all'&&r.settings.budget===B:axis==='budget'?r.settings.dimension==='all'&&r.settings.library===L:r.settings.dimension===axis&&r.settings.library===L&&r.settings.budget===B));
el('charts').innerHTML=chart(rows,t=>t.queries/t.runs,'全部任务平均查询','次')+chart(rows,t=>100*t.tasks_correct/t.runs,'整任务有证据支持的正确率','%',100)+chart(rows,t=>100*t.wrong_certainty/t.targets,'逐目标错误确定率','%',100)+chart(rows,t=>100*t.budget_exhausted/t.runs,'预算耗尽率','%',100);
el('table').innerHTML='<table><tr><th>方法</th><th>横轴值</th><th>任务正确</th><th>平均查询</th><th>平均加权成本</th><th>预算耗尽</th></tr>'+rows.map(r=>{const t=r.totals;return '<tr><td>'+r.settings.method+'</td><td>'+(axis==='library'||axis==='budget'?r.settings[axis]:r.settings.dimension_value)+'</td><td>'+t.tasks_correct+'/'+t.runs+'</td><td>'+(t.queries/t.runs).toFixed(2)+'</td><td>'+(t.relative_cost/t.runs).toFixed(2)+'</td><td>'+t.budget_exhausted+'</td></tr>';}).join('')+'</table>';}
['axis','library','budget'].forEach(id=>el(id).addEventListener('change',update));update();</script></html>'''
    (ROOT/'results/curves.html').write_text(page.replace('__DATA__', data))


if __name__ == '__main__':
    main()
