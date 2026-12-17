"""Summarize paired Qwen results and export all seventeen fault rows."""
from argparse import ArgumentParser
import csv
from collections import defaultdict

from cases import ROOT, load
from run import LLM
from score import stats

MODELS = {
    "runbook_qwen": "文字 Runbook＋Qwen 自主取证",
    "scoped_qwen_pick": "Qwen 只选一步＋程序判定",
    "raw_qwen_final": "同轨迹原始证据＋Qwen 判读",
    "compact_qwen_final": "同轨迹紧凑证据＋Qwen 判读",
    "runbook_qwen_checked": "Runbook 自主取证＋程序复核",
    "raw_qwen_final_checked": "原始包判读＋程序复核",
    "compact_qwen_final_checked": "紧凑包判读＋程序复核",
}
CONTEXT = {"strong_rule", "scoped", "strong_rule_gate", "scoped_gate"}


def report(scored):
    selected = {r["case"] for r in scored["details"] if r["method"] == "runbook_qwen"}
    rows = defaultdict(list)
    for row in scored["details"]:
        if row["budget"] == 8 and row["case"] in selected and row["method"] in (MODELS.keys() | CONTEXT):
            rows[row["method"]].append(row)
    metrics = {method: stats(subset) for method, subset in rows.items()}
    casewise = defaultdict(dict)
    for method, subset in rows.items():
        for row in subset:
            if row["variant"] == "fault":
                casewise[row["family"]][method] = row
    output = ROOT / "results" / "fault_cases_qwen.csv"
    columns = ["family", "source", "expected"]
    for method in ("strong_rule", "scoped", "scoped_gate", *LLM):
        columns.extend(f"{method}_{key}" for key in ("label", "correct", "queries"))
    with output.open("w", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=columns)
        writer.writeheader()
        for family, arms in sorted(casewise.items()):
            trace = next(iter(arms.values()))
            row = {k: trace[k] for k in ("family", "source", "expected")}
            for method, trace in arms.items():
                if f"{method}_label" in columns:
                    row.update({f"{method}_{key}": trace[key] for key in ("label", "correct", "queries")})
            writer.writerow(row)
    print("| 方式（共同回放预算 8） | 有证据正确 | 标签匹配 | 查询 | 错查 | 缺依据的确定 | 模型请求 | 记录 token |")
    print("|---|---:|---:|---:|---:|---:|---:|---:|")
    labels = {"strong_rule": "强条件规则", "scoped": "精简程序", "strong_rule_gate": "强条件规则＋阻断点限制",
              "scoped_gate": "精简程序＋阻断点限制", **MODELS}
    for key, title in labels.items():
        if key not in metrics:
            continue
        m = metrics[key]
        print(f"| {title} | {m['correct']}/{m['n']} | {m['label_match']}/{m['n']} | {m['queries']} | "
              f"{m['wrong_queries']} | {m['unsupported_decision']} | {m['requests']} | "
              f"{m['prompt_tokens'] + m['completion_tokens']:,} |")
    print(f"fault cases: {len(casewise)}; model subgroup: {len(selected)}")


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("scored", type=type(ROOT), default=ROOT / "results" / "all_scores.json", nargs="?")
    report(load(parser.parse_args().scored))
