# AI Review 全量 benchmark · 2026-12-08

本批使用 `vllm-ascend/fix_review_5` 的 `ba1cdbf6f53a0aaeb64dfa8960b2e7283dc177a4`，数据集为本仓库 v0.3.0（`79326ad67ec59fb45d81b0651d03c294b431d688`）。在 `zsl-arm64` 上同时运行 3 个 PR，每个 PR 最多同时派发 3 个 Reviewer。模型为 `deepseek-v4.1-flash`。GitHub 评论、线程和状态通过本地回放产生。

49 个首次审查和 26 个修复复查全部第一次运行成功。复查继承同批首次审查实际发布的 Findings。全程耗时约 6 小时 34 分。

## 结果

| 指标 | 结果 |
| --- | --- |
| 首次审查通过或阻塞与标注一致 | 41/47。另有 2 个协议专项，单列统计 |
| 修复复查通过或阻塞与标注一致 | 14/26 |
| 首轮可静态判断的标注问题获匹配 | 62/112，其中精确匹配 58 项，部分匹配 4 项 |
| 首轮 MUST-FIX 标注获匹配 | 28/51，预测等级可不同 |
| 已匹配且有复查标注的问题，状态更新正确 | 48/50 |

逐条匹配使用数据集自带的启发式评分器。它同时考察文件位置、用词和规则。未匹配的意见仍需人工判断，尤其是缺少文件的意见往往挂在本次修改文件上，与标注的文件路径不同。

## 查阅数据

- [逐 PR 结果](analysis/逐PR结果.csv) 包含全部 75 轮的结论、耗时、发布意见数和复查结果。
- [逐条评分](analysis/scored.json) 保存标注匹配、未匹配意见和门禁对照。[汇总输入](analysis/results.json) 保存各轮发布状态、Finding 和阶段指标。[评分脚本](analysis/score.py) 可从此目录的归档重算匹配结果。
- [运行索引](index.tsv) 列出每一轮的原始数据包。每包包含该轮完整的服务器输出，包括各阶段文件、DSH 事件与原生会话、GitHub 回放请求与结果、状态和耗时。
- [元数据](metadata) 包含被测源码、文件指纹、执行脚本、队列记录、冻结的 PR 输入及标注。[源码快照](packages/input) 提供 Ascend、上游 vLLM 与文档规则三个可离线读取的 Git 对象库。vLLM 包包含本批所需的三个固定提交。
- [SHA256SUMS](SHA256SUMS) 提供归档文件校验值。

在本目录下运行以下命令，可解开指定 PR 的一轮数据。

```sh
tar -xzf packages/run/pr-16012-R2-attempt-1.tar.gz
```

完整的阶段与会话文件位于 `runs/16012/R2/attempt-1/artifact/`。文件名带 `.part-01`、`.part-02` 的输入包按编号拼接即可解压。

```sh
mkdir -p inputs
cat packages/input/ascend.git.tar.gz.part-* | tar -xz -C inputs
cat packages/input/vllm.git.tar.gz.part-* | tar -xz -C inputs
tar -xzf packages/input/doc-quality.git.tar.gz -C inputs
```
