# 接入和评分

审查器只读独立的输入包。评判者在审查器退出后才会取得预期问题。运行前应把公开答案、审查中间文件和被测代码目录分开。可用 `bench prepare` 查看某轮的具体输入，不需要发布 PR 或进入 GitHub Actions。

## 一次审查的输入输出

| 文件 | 含义 |
|---|---|
| `input.json` | 该时点的标题、正文、提交信息、变更路径、适用领域和代码版本。UT 还指定一条目标规则和可选子条款。 |
| `diff.patch`、`base/`、`head/` | 当前 PR 的完整 diff 与前后源码。 |
| `vllm/`、`vllm-release/` | 与本次 head 配套的上游版本，有兼容版本时还提供发行版源码。 |
| `rules/` | UT 读取 `target.md` 和所引用的资源。E2E 使用完整的冻结规则。 |
| `history.json` | 首轮为空。复查时包含已有问题和可对应的讨论。 |
| `previous.diff`、`changes.diff`、`base.diff` | 复查时提供旧 PR、两次提交之间的差异，以及基线变化时的主干差异。 |

自定义审查命令从工作目录读取以上文件，将一个 JSON 对象写入环境变量 `BENCH_RESULT` 指向的文件。`BENCH_INPUT` 是 `input.json` 的绝对路径。不要把输出打印到标准输出代替写文件。下面展示一个首轮结果。

```json
{
  "findings": [
    {
      "id": "A1",
      "path": "src/cache.py",
      "line": 36,
      "description": "The last slot is skipped.",
      "evidence": "With a one-slot allocation the loop executes zero times.",
      "suggestion": "Include the last allocated index.",
      "severity": "MUST-FIX",
      "rule": "general#logic-boundary"
    }
  ],
  "updates": []
}
```

`id` 由审查器分配。文件级意见用 `line: null`，无对应规则时用 `rule: null`。严重度为 `MUST-FIX`、`SHOULD-FIX` 或 `NIT`。复查只在 `findings` 中写新增问题，旧问题以原 ID 给出判断。

```json
{
  "findings": [],
  "updates": [
    {"id": "A1", "status": "resolved", "reason": "The new bound includes the final slot."}
  ]
}
```

如果需要，可附带 `gate`（`blocked` 或 `passed`）、`seconds`、`usage`（`total`、`complete` 和可选 `cost_usd`）及 `diagnostics`。没有实际 gate 时，从本次是否提出 MUST-FIX 推断首轮状态。耗时报告将源码准备与审查分开。缺少 token 或费用记录时请同时看样本数。

## 导入已有结果

以 `<case-id>/<lane>/result.json` 存放第三方输出，`lane` 取 `r1`、`seeded` 或 `natural`。只跑首轮也可直接使用 `<case-id>/result.json`。失败时写同级 `status.json`，例如 `{"status":"failed"}`。外部导入只能统计有结果或状态文件的任务。`bench run` 还会记录完整的任务清单。

```bash
bench evaluate --results runs/external --suite e2e --out reports/initial
bench evaluate --results runs/external --suite e2e --human reports/reviewed.json --out reports/checked
bench compare reports/baseline/report.json reports/checked/report.json --out reports/delta.json
```

单轮预测没有确定的语义匹配时，保留待判定状态。同一行的两个问题可能有不同根因，同一个问题也可能被定位在不同的调用方。判定时检查触发条件、违反的约定、后果和修复方向。

| 判定 | 如何处理 |
|---|---|
| `EXACT` | 确认命中，用 `gold` 指向真实问题 ID。UT 固定为 `target`。 |
| `PARTIAL` | 涉及同一问题但缺了必要条件或后果。填写 `gold`，严格召回不计分。 |
| `DUPLICATE` | 同一根因重复提交。只给首次有效命中计分。 |
| `FALSE_POSITIVE` | 有明确反证，必须说明为什么不成立。 |
| `NOISE` | 没有可执行改进的偏好或无关建议。 |
| `OUT_OF_SCOPE` | 超出本次检查范围，单独记录。 |
| `NEW_VALID` | 真实且此前未收录。给出 `rule`、`severity`、`root_cause` 和可复核的 `reason`。没有合适的规则时先用 `unmapped`，归类后再进入正式答案。 |
| `PENDING` | 证据不足，排入待核对清单。 |

手工复核时复制 `audit.json`，保留每个任务的 `fingerprint` 和预测 ID，填写判定、依据与相应字段。UT 中还要标明 `target` 布尔值，区分目标规则和附带发现。可以额外标注证据、建议、锚点质量。人工判定优先于模型判定。

自动评判可指定 `--judge-command`，同时传入对应的代码仓库和技能路径。评判命令在新的输入包中运行，从 `BENCH_JUDGE_INPUT` 读取评分说明、预期问题和预测，在 `BENCH_JUDGE_OUTPUT` 中写入判定对象数组。可用 `--model-records reports/initial/model.json` 复用判定，再用 `--human` 覆盖有争议的项目。

## 如何读分数

- **UT** 对每条规则分别计算检出率和正确放行率，取二者平均，再对有正反两种已判样本的规则取宏平均。另列例外误报率、已判比例和有效规则数。在合规或例外样本中确认了新的目标违规，该样本标成 `RECHECK`，先复核数据。
- **E2E** 首轮精确率为已确认命中及新增真实发现占范围内已判意见的比例。召回率为已命中的已知问题数除以已知问题总数。重复、部分命中和噪声都不给严格命中分。另列每个 PR 和每条规则的表现、MUST-FIX 检出与定级、误拦截、漏拦截以及剔除提交格式后的成绩。
- **复查** 分开统计已映射、已明确复查、正确状态、错误关闭、错误保留及沿用旧状态。端到端复查率以应复查问题总数为分母。只查了 1 个且查对，若应查 4 个，则端到端复查率为 25%。新发现另计。
- **缺失和分歧** 失败、跳过、待判定均可见。缺陷指标只覆盖执行成功的审查，需同时看完成率。`NEW_VALID` 可以提高单次精确率，但不直接提高该次召回率。两次结果中任一有新发现，`compare` 会标为临时结果并列出需要共用答案的任务。

检查 `triage.json`，确认新问题后补入下一版答案。对输入未变的运行可用 `bench evaluate --regrade --results … --out …` 重算，重新复核受影响的匹配。模型可见的首轮历史、代码或规则变化时需重新运行。`compare` 要求测试集、数据指纹和任务清单相同。
