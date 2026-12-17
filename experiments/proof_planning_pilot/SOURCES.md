# 相关原理与候选方法定位

以下为原始论文或作者资料，作为方法定位依据，不将文献中不同任务的数值移作本实验结果。

- [Diagnosis determination: decision trees optimizing simultaneously worst and expected testing cost, ICML 2014](https://proceedings.mlr.press/v32/cicalese14.html)：将诊断作为付费查询变量直到结论可确定的决策树问题，说明应同时考虑期望与最坏成本。本实验是领域适配，不是该论文完整复现。
- [Approximation Algorithms for Stochastic Boolean Function Evaluation and Stochastic Submodular Set Cover](https://arxiv.org/abs/1303.0726)：支持条件可以视为需要逐步揭示变量的逻辑函数；一般自适应取证和成本优化已有研究。本实验没有证明独立变量、次模等假设，因此不引用其近似保证作为自身保证。
- [Bertsekas：Rollout、策略改进与多步前瞻的作者资料](https://web.mit.edu/dimitrib/www/RLbook.html)：用基策略估计后续成本，再进行前瞻选择是已有rollout思想。当前cost_rollout采用有限开发经验模型，不声称原创通用算法或无条件改进保证。
- [Cost-Optimal Decision Diagrams for Stochastic Boolean Function Evaluation, 2026](https://arxiv.org/abs/2606.24672)：进一步说明成本最优决策结构与贪心/搜索权衡已有相关工作。本文未实现其分支定界算法。

业务上的候选增量，是把对象、窗口、版本、观测覆盖及SOP证据组合放进受约束的查询选择，并在共享、多目标和经验分布偏移时评价实际收益。其独立新颖性仍待更完整的文献比较及真实实验确认。
