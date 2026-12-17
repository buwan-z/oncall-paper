# 串联缺口：可复核的补查闭环

案例：`case-c77c89c393adb585`。来源：合成机制验证。初始会话候选数：2。

目标是核验指定客户端收到的字段；用户没有提供正确会话、Consumer或实际生效版本。

| 次序 | SOP需求路径 | 调用 | 图变化 | 重绑结果 |
|---:|---|---|---|---|
| 1 | field_verdict → contract → session | `resolve_client` | ATTACHED_TO; new nodes=0 | session=1, consumer=0, contract=0 |
| 2 | field_verdict → contract → consumer | `resolve_handler` | HANDLED_BY; new nodes=1 | session=1, consumer=1, contract=0 |
| 3 | field_verdict → contract | `resolve_contract` | EFFECTIVE_RULE; new nodes=0 | session=1, consumer=1, contract=1 |
| 4 | field_verdict → samples | `read_samples` | observation; new nodes=0 | session=1, consumer=1, contract=1 |

最终状态：**FIELDS_COMPATIBLE**，查询4次，其中3次追加关系；每次补查后重新绑定。

完整对象ID、请求参数和响应见 `results/examples.json` 对应case_id。

固定条件规则也可完成相同序列；一次性补查只解除初始会话缺口，不能继续推导后续缺失关系。
