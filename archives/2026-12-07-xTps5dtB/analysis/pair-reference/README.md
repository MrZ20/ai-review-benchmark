# 重算 15 个 PR 的配对结果

这个对照使用数据集 v0.3.0 的官方 `heuristic` 匹配器，重新给同一批 15 个历史 PR 的新旧首轮结果评分。它比较三态结论及既有静态标注的命中情况。配对中有 21 条静态标注，旧版发布 43 条意见，新版发布 40 条意见。

## 运行

准备归档恢复出的批次目录，以及检出 `79326ad67ec59fb45d81b0651d03c294b431d688` 的干净 benchmark 仓库。批次目录需包含 `inputs/ascend.git`、`jobs/results-index.json` 和 `runs/`。使用装有数据集 Python 依赖的虚拟环境，执行以下命令。三个路径参数均可指向自己的目录。

```bash
python rescore_pair.py /path/to/restored-batch /path/to/benchmark \
  --verify /path/to/scorer-paired.json --output /tmp/recomputed-paired.json
```

脚本从本批索引定位每个已发布的 R1，读取该 attempt 的 `status.json`、`artifact/state.json` 和 `artifact/result.json`，核对发布与脱敏退出码及两轮的 base/head。随后使用冻结的 Ascend Git 对象计算官方 scorer 读取的 diff。整个评分过程在本地运行。

## 对照数据

`previous-r1.json` 来自早期批次 `benchmark15.UDk0Ux4Z` 的最终成功 attempt。它保存每个 PR 的原始 Finding 顺序、路径、行号、严重程度、规则和正文，以及 PR 状态、覆盖声明与冻结提交。它也保存用于追溯来源的结果、状态和退出记录哈希。复算读取的是意见正文；不需要旧模型会话、人工标注映射或先前计算的匹配结果。两批源码包用官方规则加载器提取的 78 个规则 ID 完全一致。

`--verify` 对比新旧汇总、逐 PR 的结论和每条已匹配 Finding 的全部明细。早期报告里 `old_source` 带临时目录前缀，验证时转换为上一批的相对产物路径。`--output` 输出相同口径的可移植 JSON。默认不调用模型，也无需联网。
