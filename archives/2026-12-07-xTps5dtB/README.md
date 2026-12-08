# vLLM Ascend AI Review 首轮回放归档

2026 年 12 月 7 日 20:56（纽约时间），本批按用户要求暂停。计划包含 49 个 PR 的首轮审查（R1），以及数据集中 26 个 PR 自带的后续修复复核（R2）。暂停时 **45 个 R1 已完成**，均在第一次尝试中成功发布到本地 GitHub 回放环境。模型输出和门禁均来自冻结的历史改动。

| 轮次 | 已完成 | 人工中断 | 未启动 |
| --- | ---: | ---: | ---: |
| R1 | 45 | 1（#23537） | 3（#23538、#23614、#24063） |
| R2 | 0 | 0 | 26 |

#23537 保留中断前的阶段记录。评估分母仅纳入已经发布最终结果的轮次。R2 的设计是沿用对应 R1 实际发布的问题，加上数据集附带的开发者回复，检查修复后的状态；本批尚无 R2 观测值。

## 数据入口

- [75 轮索引](index.tsv)列出每轮状态、原始包和可在线阅读的结果。[已发布的逐 PR 结果](analysis/published/)含每个成功轮次的 result、state 和 metrics。
- [阶段报告](analysis/阶段报告.md)、[逐条评分](analysis/scorer-official.json)和[15 个相同 PR 的配对结果](analysis/scorer-paired.json)用于离线分析。#21675 的八个子任务另有[时间线](analysis/performance/21675-child-timeline.csv)。
- [每个 PR 的原始包](packages/run/)保留阶段输入、报告、命令、工具输出、DSH 事件及原生父子会话、GitHub 回放请求和发布回执。完整 45 轮有 296 份原生会话，中断轮有 4 份。每个 PR 可单独取回。
- [冻结的代码包](metadata/code.tar.gz)、[工作区差异](metadata/worktree.patch)、[实验参数](metadata/experiment.json)和[暂停时的队列](metadata/jobs/state.json)记录本次使用的版本与模型设置。完整还原还包括执行器、预检、全部计划输入和评分参考。
- [原始输出文件清单](batch-files.jsonl.gz)记录脱敏后批次中每个文件的大小、SHA-256 或符号链接目标。[分包清单](packages.json)记录分片顺序和拼接校验值；单片最大 32 MiB。所有数据均直接存储在本分支。

## 还原与复算

使用 Python 3.12 或更新版本。从本分支的仓库根目录运行以下命令。目标目录须为新路径。

```bash
archive=archives/2026-12-07-xTps5dtB
python3 "$archive/restore.py" ../review-21675 --pr 21675
```

完整还原含三份固定 vLLM 提交的独立 Git 缓存。要在其他电脑读取原 vLLM 缓存，可在还原时改为相对路径。

```bash
python3 "$archive/restore.py" ../review-all --portable
```

省略 `--portable` 会保留记录时的 Git alternates 文件，适合逐文件对照。独立缓存仍会解到 `offline-inputs/vllm.git`。单 PR 还原不加载大体积 Git 镜像。

在本分支的普通 clone 中，可从相同的冻结基准代码复算评分。下面的命令使用本地虚拟环境，不需要模型网关。

```bash
git worktree add --detach ../benchmark-v030 79326ad67ec59fb45d81b0651d03c294b431d688
python3 -m venv ../benchmark-venv
. ../benchmark-venv/bin/activate
python -m pip install -r ../benchmark-v030/requirements.txt
python "$archive/analysis/report_batch.py" ../review-all ../benchmark-v030 --out ../review-score.json
python "$archive/analysis/pair-reference/rescore_pair.py" ../review-all ../benchmark-v030 \
  --verify "$archive/analysis/scorer-paired.json" --output ../review-pair-score.json
```

## 运行的版本

| 项目 | 本批值 |
| --- | --- |
| 数据集 | `MrZ20/ai-review-benchmark` v0.3.0，`79326ad67ec59fb45d81b0651d03c294b431d688` |
| 被测代码 | `fix_review_5` 工作区快照，基于 `812749421c2b0e28bd8d06af79f67a9e1f476c7e`，含当时未提交的修改 |
| 冻结源码包 SHA-256 | `44ea37e1c89fa110045e292d369651024caeb55ba1daae4a1605460d81d0042c` |
| 使用的模型 | `deepseek-v4.1-flash`。Preprocessor、Reporter 使用 `low`，Lead 与 Reviewer 调查阶段使用 `high` |
| 执行方式 | PR 串行，每个 PR 最多同时运行 3 个 Reviewer；每个案例使用其冻结的 Ascend base、head、实际 merge-base 和对应 vLLM pin |

`experiment.json` 和 `source.sha256` 标识实际运行的代码。被测 `lead.md` 的 SHA-256 为 `55265cc01153c84895ff7859a8332a538a8aab06f89b082d0302fd91b5a80a73`。暂停后调整的提示词要求等待前检查活跃 Reviewer、有空位就补派、全部任务开始后只等尚未完成者。该版文件 SHA-256 为 `7aecb3b69962df22ef9f15f43ac87704c612d2745e99a1350fce8f84c292186f`，其调度收益需要另行实测。

## 如何读单个 PR

从 `jobs/results-index.json` 按 PR、轮次和成功 attempt 定位记录。本批使用匿名回放作者，保留冻结的 PR 标题，历史正文因数据集未收录而留空。冻结标注留在评分端。GitHub 评论与 commit status 均在本地回放。

| 要回答的问题 | 记录及含义 |
| --- | --- |
| 为什么按这些模块分工？ | `context/manifest.json` 记录冻结输入，`preprocessor/plan.json` 记录分组，`lead.json` 关联 Reviewer 与任务。 |
| 谁发现了问题？ | `lead/reviewer-N.json` 记录候选、交接与未完成的静态调查。单组 PR 直接运行 Reviewer，多组 PR 由 Lead 派发原生子会话。 |
| 谁决定是否阻塞？ | `reporter/result.json` 给出意见、等级及理由。`result.json` 含编排器计算的覆盖状态，`state.json` 含已发布 Finding ID、状态与轮次历史。最终 commit status 可由 `published-gates.json` 核对。 |
| 如何追查耗时？ | `metrics.json` 记录三个阶段的耗时。DSH 的 `events.jsonl` 是阶段事件流，原生会话文件名为 `session.v4.jsonl`。会话头的 `parentSession` 与 `subagent/descriptor` 可区分父子 Reviewer；`tool/call`、`tool/result` 和 `turn/end` 可用来重建派发与等待时间线。 |
| 如何识别模型返回的 reasoning？ | 在 DSH 原生会话中，消息类型为 `assistant/message`，消息的内容块以 `type=reasoning` 标识。按阶段、会话 ID、父会话和时间戳关联。统计文件统计带该类块的消息数，不能用消息数推算推理 token 或费用。 |

45 个完整首审共提交 165 份 Reviewer 笔记。每条意见的最终依据以候选笔记、冻结源码及 Reporter 公开给出的理由为准。运行环境对归档产物执行凭据脱敏；命令、路径、PR 内容和回放身份等与实验有关的信息仍可能出现在原生会话记录中。

## 评分口径

45 个已完成案例中，44 个评缺陷质量，1 个是长 diff 协议专项 #23221。历史基准将输入截断到 80,000 个字符并要求声明覆盖不完整，本次实现读取了该 PR 的完整 diff。基准给 #23221 的期望是 `incomplete`，本次为 `blocked`，其 6 条意见均记为 `UNJUDGED`。另一协议案例 #24063 尚未运行。

**二态门禁**回答 CI 最终是否放行。44 个质量案例中，30 个期望拦截，实际拦住 24 个、放行 6 个；14 个期望放行，实际放行 10 个、拦住 4 个。合计 **34/44（77.3%）** 与标注一致。

**三态结论**同时考察是否完成静态审查。官方评分器把已通过的轮次记为 `passed`，其余轮次依照覆盖声明记为 `blocked` 或 `incomplete`。在期望拦截且实际被 CI 拦住的 24 个 PR 中，有 9 个仍含静态待办，三态结果为 `incomplete`。质量案例三态一致 **25/44（56.8%）**；纳入已完成的协议案例则为 **25/45（55.6%）**。

166 条已发布意见中，158 条进入质量评分，另有 6 条协议意见和 2 条对应静态不可判定事项。官方 v0.3 启发式评分器使用位置、英文词汇与规则做一对一匹配，按 `EXACT` 和 `PARTIAL` 单列。

| 口径 | 匹配的静态标注（共 90 条） | 可评意见中匹配已有标注（共 158 条） | 匹配的 MUST-FIX 标注（共 45 条，预测等级可不同） |
| --- | ---: | ---: | ---: |
| EXACT | 39（43.3%） | 39（24.7%） | 17（37.8%） |
| EXACT 或 PARTIAL | 44（48.9%） | 44（27.8%） | 18（40.0%） |

114 条未匹配意见需结合源码逐条裁定。比如 #22394 的报告在写入处指出同一缺陷，标注锚定消费处，自动评分漏记；Reporter 将它评为 SHOULD-FIX，严重性仍有单独复核空间。`scorer-official.json` 保存机械匹配理由和逐条分母，阶段报告记录案例复核。

`scorer-paired.json` 对上一批也跑过的 15 个 PR 使用同一评分器重新匹配。两批含部分匹配的静态标注命中从 10/21 变为 11/21，MUST-FIX 标注命中从 6/12 变为 5/12。二态一致从 12/15 变为 11/15，三态一致从 12/15 变为 8/15。两批各运行一次，外层并发与重试条件也有差异，归因到具体改动需要配对复测。

## 凭据处理与复现边界

完整会话、模型返回的 reasoning、规则正文和工具输出按归档要求公开。正式运行使用的网关 Key 已脱敏。冻结的 doc-quality 配置另含代理认证信息，发布副本移除了两个代理 URL 的登录部分，涉及 9 个正式运行副本和 2 个预检副本。对应 Git 缓存以干净对象重建；289 个文件路径中，仅该配置的内容改变。实验服务器上的原始记录保持原样。

| 项目 | 提交 |
| --- | --- |
| 测试时的 doc-quality 版本 | `9b97d74bb8b35746de34f752973ea834478f532f` |
| 归档中内容脱敏后的版本 | `8ccfd56e08c756894879e98d3bb2f0a9b9e8a30c` |

冻结程序包和历史产物中的原始版本标识按实测保留。分析已有报告与重算评分直接使用归档即可。若另行发起模型回放，使用这份公开规则镜像时，需要在回放用的程序副本中把 `DOC_RULE_REVISION` 改成表中的脱敏提交。ARM64 镜像记录在 [runtime-image.json](metadata/runtime-image.json)，归档覆盖实验文件和源码输入；重新调用模型需要另行准备运行镜像与网关凭据。
