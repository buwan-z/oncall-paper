"""Render user-facing explanations from the verified program result.

The model chooses presentation options. Evidence and diagnosis stay attached
to the original program result, including when the presentation request fails.
"""
from cases import TOOLS

FINDINGS = {
    "WRONG_APP": ("实际连接使用了另一个应用标识。", "核对 WebSocket 请求中的 app_id。"),
    "RULE_MISSING": ("已部署配置和运行时订阅都缺少目标设备及 Topic。", "核对并补齐目标订阅规则。"),
    "RULE_NOT_LOADED": ("已部署配置包含目标订阅，但运行时尚未加载。", "核对配置加载或 reload 记录。"),
    "FIELD_MISMATCH": ("目标会话已收到消息，字段与会话规则不符。", "对照生效规则和收到的原始字段。"),
    "SOURCE_IDLE": ("目标源在应当发送的观察窗口内没有发送。", "检查模拟器任务和发送条件。"),
    "NORMAL_IDLE": ("此次观察窗口没有触发新数据，目标会话也没有收到更新。", "在下一次符合条件的触发下观察目标事件。"),
    "BROKER_MISMATCH": ("发送端和目标 Mapper 配置的 Broker 端点不一致。", "核对实际发送地址和 Mapper 订阅地址。"),
    "BROKER_MAPPER_REJECT": ("Broker 收到了目标事件，投递时被拒绝。", "检查 Broker 投递和目标 Mapper 订阅状态。"),
    "DMI_REJECT": ("目标事件从 Mapper 上报时，DMI 拒绝了同一事件。", "检查该事件的 DMI 返回及上报条件。"),
    "REGISTRY_FAILURE": ("目标会话报了注册查询错误，且查询返回 503。", "核查本次注册服务访问及目标通道。"),
    "PRODUCER_CONSUMER_LINK": ("Producer 已发布目标事件，Consumer 报告对应的订阅错误。", "核对注册地址、连接和实际订阅 Topic。"),
    "WS_ROUTE_ERROR": ("当前 WebSocket 路由握手失败，预期路由可以连接。", "核对客户端地址与 WebSocket 路径。"),
    "APPLICATION_DISPLAY": ("目标 WebSocket 已收到数据，同一消息的页面映射出现错误。", "核对应用的字段映射与显示条件。"),
    "PRODUCER_DOWN": ("发送端尝试上报时，目标 Producer 未运行且没有接受目标事件。", "检查该实例状态、事件和启动条件。"),
    "NODE_EDGE_DOWN": ("目标节点未就绪，边端转发也出现中断。", "核对该节点上实际承载的上报链路。"),
    "RESOURCE_EVICTION": ("目标 Consumer 被驱逐，节点记录了磁盘压力。", "查受影响组件的 Pod 事件和节点资源。"),
    "CONSUMER_DOWN": ("目标 Consumer 已退出，目标入口握手失败。", "核对实际连接后端及容器终止事件。"),
    "BUILD_MISMATCH": ("实际运行构建与发布要求不一致，目标会话报了协议拒绝。", "核对运行镜像和所需兼容能力。"),
    "DELIVERED": ("目标 WebSocket 会话在观测窗口内收到了新数据。", "若页面仍旧，检查应用收数后的处理。"),
    "UNKNOWN": ("当前观测不足以确认原因。", "补查列出的观测缺口后复核。"),
}
STYLES = ("conclusion_first", "evidence_first")


def explanation_options(result):
    confirmed = result.get("confirmed", {})
    evidence = sorted(set(result["evidence"]) | set(confirmed.get("evidence", [])))
    return {"label": result["label"], "session": result["session"], "evidence": evidence,
            "gaps": result["gaps"], "styles": STYLES, "finding": FINDINGS[result["label"]][0],
            "next_step": FINDINGS[result["label"]][1]}


def present(result, choices):
    """Select only known values and render facts without a model-authored field."""
    plan = explanation_options(result)
    focus = choices.get("focus") if isinstance(choices, dict) else None
    style = choices.get("style") if isinstance(choices, dict) else None
    valid = style in STYLES and focus in [*plan["evidence"], "none"]
    evidence = plan["evidence"]
    if valid and focus in evidence:
        evidence = [focus, *[item for item in evidence if item != focus]]
    refs = "、".join(TOOLS.get(ref.split("/")[0], ref) + " [" + ref + "]" for ref in evidence)
    proof = f"依据为{refs}。" if refs else ""
    finding = plan["finding"]
    if result["label"] == "UNKNOWN" and "confirmed" in result:
        finding += result["confirmed"]["finding"] + "。"
    if result["label"] == "UNKNOWN" and result["gaps"]:
        checks = dict.fromkeys(TOOLS.get(key.split("/")[0], key) for key in result["gaps"])
        finding += "仍需核对" + "、".join(checks) + "。"
    text = (proof + finding if style == "evidence_first" and valid else finding + proof) + plan["next_step"]
    return {**plan, "evidence": evidence, "text": text, "model_style_accepted": valid}
