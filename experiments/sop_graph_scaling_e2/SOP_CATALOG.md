# SOP 目录与证据目标

8份核心调查流程＋16种专门适用条件；独立诊断机制为8类，不将手册数量当作机制数量。

| 序号 | SOP | 调查目标 | 适用条件 | 工具 |
|---:|---|---|---|---|
| 1 | [业务对象与订阅目标核对](sops/binding.json) | identity | 统一订阅异常症状 | session, rule |
| 2 | [源端窗口内活动核对](sops/source_activity.json) | activity | 统一订阅异常症状 | source_summary, source |
| 3 | [会话连接状态核对](sops/session_connection.json) | connection | 统一订阅异常症状 | session |
| 4 | [声明与实际生效版本核对](sops/effective_contract.json) | contract | 统一订阅异常症状 | session, rule, discovery |
| 5 | [实际内容与契约核对](sops/content.json) | content | 统一订阅异常症状 | session, rule, ws, source, field_policy |
| 6 | [客户端空闲超时与重连](sops/client_timeout.json) | continuity | 统一订阅异常症状 | client, stream |
| 7 | [控制面错误与目标接收分别核对](sops/control_delivery.json) | control | 统一订阅异常症状 | registry, session, rule, ws, source, field_policy |
| 8 | [证据覆盖与缺口收敛](sops/coverage.json) | coverage | 统一订阅异常症状 | session, rule, source_summary, ws |
| 9 | [Topic 不一致专项](sops/topic_mismatch.json) | identity | rule.topic_variant = other | rule, session |
| 10 | [旧会话调查窗口专项](sops/old_session.json) | connection | session.epoch = old | session |
| 11 | [Consumer 实例变化专项](sops/consumer_replaced.json) | identity | discovery.replaced = True | discovery, session, rule |
| 12 | [raw 模式内容核对](sops/raw_mode.json) | content | session.mode = raw | session, rule, ws, source, field_policy |
| 13 | [filtered+raw 模式内容核对](sops/combined_mode.json) | content | session.mode = filtered+raw | session, rule, ws, source, field_policy |
| 14 | [注册缓存与声明差异专项](sops/registry_cache.json) | contract | registry.cached = True | registry, session, rule, discovery |
| 15 | [共享会话多源时间轴核对](sops/merged_activity.json) | continuity | client.multi_source = True | client, stream |
| 16 | [共享会话局部目标缺样本](sops/partial_target.json) | coverage | ws.partial_targets = True | ws, session, rule, source_summary |
| 17 | [字段包含与排除策略专项](sops/field_exclusions.json) | content | rule.has_exclusions = True | rule, session, ws, source, field_policy |
| 18 | [前缀订阅规则干扰专项](sops/prefix_rules.json) | identity | rule.prefix_peer = True | rule, session |
| 19 | [设备映射缺失核查](sops/missing_device_mapping.json) | coverage | discovery.device_mapping_missing = True | discovery, session, rule, source_summary, ws |
| 20 | [会话映射缺失核查](sops/missing_session_mapping.json) | coverage | discovery.session_mapping_missing = True | discovery, session, rule, source_summary, ws |
| 21 | [配置版本冲突核查](sops/version_conflict.json) | contract | discovery.version_conflict = True | discovery, session, rule |
| 22 | [源台账采样覆盖核查](sops/sampled_source.json) | activity | source_summary.complete = False | source_summary, source |
| 23 | [WebSocket 观测未取得核查](sops/ws_unavailable.json) | coverage | ws.available = False | ws, session, rule, source_summary |
| 24 | [统计窗口不匹配核查](sops/aggregate_window.json) | activity | source_summary.exact_window = False | source_summary, source |

库规模取前8、16、24份。每个步骤身份为SOP ID/step ID；实际相同请求允许跨流程与目标复用。专门流程复用核心证据目标，其适用条件与分支在工具返回后求值。
