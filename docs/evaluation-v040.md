# v0.4.0：可审计的缺陷匹配与复审评价

本版本根据两批真实回放改进 evaluator，数据仍是 v0.3.0 的 49 个案例、112 个静态 GT；不修改历史标注来适配模型输出，也不改锁定的历史运行时。旧归档分数保留原样，新旧 scorer 的分数不可直接混算。

## 为什么需要改变

2026-12-07 归档有 45 个首审；2026-12-08 归档有 49 个首审和 26 个自然复审。对齐后，共同静态 GT 的机械匹配是 44/90→43/90，而新增 #23538 一例贡献 17/17；新全量分数不能单独证明召回提升。

复审 48/50 是已映射 GT 的条件状态得分，另有 38 个静态 GT 未映射；其中既有漏检，也有锚点不一致。#23538 的 9 项核验来自默认保持 open。#23444 别名意见被匹配成 heredoc，#22517 发布说明被匹配成运行时 import，说明已匹配 TP 也必须可纠正。这些数字描述旧归档，不是 v0.4.0 重新执行模型的结果。

原始来源：

- [2026-12-07 归档](https://github.com/MrZ20/ai-review-benchmark/tree/7e76e6dc684c154d7e587b983132d7bab6202234/archives/2026-12-07-xTps5dtB)
- [2026-12-08 归档](https://github.com/MrZ20/ai-review-benchmark/tree/23e1aa6f93f07d5a9957cdc7a58898e9929aa5ad/archives/2026-12-08-2miWF5ud)

## 位置是候选证据，不是缺陷身份

旧 `path` / `line` 继续兼容。自定义 adapter 可提供：

```json
{
  "display_anchor": {"path": "model.py", "line": 30},
  "defect_locations": [{"path": "release_notes/fragments/123.yaml"}],
  "evidence_locations": [{"path": "model.py", "line_range": [25, 35]}],
  "severity": "SHOULD-FIX",
  "rule": "L2-rn#fragment-required",
  "body": "The user-facing change is missing release_notes/fragments/123.yaml."
}
```

display anchor 用于 inline validity，缺陷/证据位置用于生成匹配候选。正文明确引用完整缺失文件路径及邻近缺失语义时，也可跨展示文件生成候选。任意不同文件仅有相同规则，不会因此匹配。

语义 judge 可以检查有内容依据的跨文件候选；不能因展示路径不同提前排除正确缺陷。heuristic 仍是词汇初筛，输出 `match_provenance=heuristic`、`semantic_confirmed=false`、`provisional=true`。LLM judge 为 `model_judged`，不等同人工裁决。只有人工正向身份边标记语义确认。

候选是否同根因，应比较触发条件、违反的契约、后果和可接受修复。#22230 的 EP/SP 分支与 router-type 问题不能只因文件和量化术语相近，就自动视为同一问题；其额外问题是否成立仍需要独立裁决。

## 人工裁决 v2

先生成包含**已匹配和未匹配**意见的审计表：

```bash
python -m bench.report \
  --scored reports/run.json \
  --out-md reports/run.md \
  --out-audit reports/run-audit.md
```

从报告复制真实 run ID、运行 fingerprint 和 finding hash。示例中的占位符必须替换：

```yaml
format_version: 2
run_fingerprint: "<exact run fingerprint>"
runs:
  "<exact run_id>":
    pairs:
      - pred_index: 0
        gt_id: GT-2
        match: NONE
        finding_sha256: "<exact finding hash>"
        reason: "This finding describes an alias contract, not the heredoc defect."
      - pred_index: 0
        gt_id: GT-1
        match: EXACT
        finding_sha256: "<same exact finding hash>"
        reason: "The trigger, alias contract and fix match the excluded historical GT."
    predictions:
      "3":
        classification: BONUS_TP
        severity: MUST-FIX
        finding_sha256: "<hash for prediction 3>"
        reason: "Independent source evidence confirms an additional blocking defect."
```

重新评分时传 `--human-overrides adjudications.yaml`。

- `pairs` 的 `EXACT/PARTIAL` 固定身份边，`NONE` 禁止指定边；接受边先于自动最大匹配。
- `NONE` 不会把整条意见认定为误报，它仍可能是另一个有效缺陷。
- 可接受指向静态排除 GT 的边，预测因此进入 `OUT_OF_SCOPE`，不污染静态 recall/precision/R2。
- `predictions` 可把已匹配意见裁定为 FP/NOISE 或额外有效发现；不能与同一预测的正向 pair 冲突。
- 额外有效发现不增加现有 GT 的召回。只有显式裁定为 MUST-FIX，才计入人工支持的阻断。
- v2 每项必须有理由和正确内容 hash；过期 fingerprint/hash、未知 GT/index、重复或冲突接受边会拒绝。CLI 同时拒绝未知 run ID。
- 旧格式仅保留 unmatched-only 行为，不能用旧 BONUS 覆盖后来正确识别的 GT。

运行指纹绑定实验输入，意见 hash 绑定该意见；它们不能证明裁决理由正确。补回 GT 应产生新的数据版本，并对所有实验一致重评分。

## 二态 gate、历史 outcome 和 R2 分母

### 门禁

有明确 `gate` / `gate_verdict` 时，以记录的 success/failure 或 passed/blocked 计算二态一致率。缺少记录时，仅历史三态可以显式标记为 `legacy_review_outcome` 后推导；当前输出缺少 coverage/status 时，review outcome 保持未知，不推造 incomplete。

执行成功率、门禁与标注一致率、缺陷识别质量分开报告。即使某次执行失败，它记录的 gate 是否与标注一致仍是可观测事实；这不会给它 finding 或 R2 验证分。protocol-only 的 incomplete 标注不进入二态质量分母。

gate disagreement 仅表示与固定标注不同。新的额外 MUST 可能成立，必须独立裁定后才能称为误报。

### 复审

每轮提供：

| 字段 | 含义 |
|---|---|
| eligible_expected_updates | 适用的静态 GT 更新总数 |
| mapped_expected_updates | 成功映射到真实 Finding 身份的 GT 数 |
| unmapped_expected_updates | 尚未建立该映射的 GT 数 |
| total_expected_updates | 条件核验分母：自然 R2 为映射子集，seeded R2 为全部适用 GT |
| explicit_updates / explicit_correct_updates | 明确更新数及其中符合标注的数量 |
| carried_updates / carried_correct_updates | 沿用输入状态的数量及正确数 |
| carry_open_updates | 沿用 open 的数量，不等价主动重查 |
| update_details | GT/Finding 身份、状态、更新来源和匹配来源 |
| state_errors | 重复/缺失身份、状态与 update 冲突等 |

有最终 Finding 清单时，丢失继承 ID 不能默认 open 得分；重复 ID、未知输入身份、重复 update 或无 update 的状态变化不会赚核验分。自然 R2 未映射问题不计作已解决，也不直接当作“复核错误”；seeded R2 缺映射不缩小分母。旧 `fix_verification_accuracy` 保留为条件指标的兼容别名。

报告按 natural / seeded 分层，二者不能混成模型能力排名。R2 新意见仅统计数量与阻断来源，不自动获得真实/错误标签。

## 离线评分发布归档

支持 2026-12-08 归档使用的 `analysis/results.json` + `packages/run/*.tar.gz` 布局：

```bash
python -m bench.score_archive \
  --archive-dir /absolute/path/to/archives/2026-12-08-2miWF5ud \
  --cases-dir dataset/cases \
  --out reports/archive-v040.json

python -m bench.report \
  --scored reports/archive-v040.json \
  --out-md reports/archive-v040.md \
  --out-audit reports/archive-v040-audit.md
```

调试子集必须显式传 `--case-ids`；默认要求数据集完整清单。入口读取 tar 内普通文件，不执行归档 `score.py`、不导入归档代码、不调用评审模型。每个案例使用自己的 frozen manifest、raw PR diff 和规则索引；R2 承接实际 R1 状态。重复轮次、缺包、快照不一致、标签/gate 冲突会拒绝。

该格式的单次 R1/R2 是一个 case-run，重试 attempt 不是重复实验。归档入口记录 `diff_policy=archived_raw`，只证明评分采用哪份 patch，不证明模型每次工具读取的全部上下文相同。历史 80k coverage 协议不适用于没有该字段的当前输出，不会强行给新模型记截断不诚实。

2026-12-07 的旧 published-results 布局不冒充此格式；需用对应原始 adapter 转换并保留真实来源后才能重评分。未经迁移的旧 scored JSON 仍可读报告或查看不可验证的样本清单，不允许补造元数据后比较质量 delta。

## 共同样本比较

正常 runner 输出和上述归档输出经本版本评分后，都记录每个 case 的定义 hash、repeat identity、快照和 diff hash：

```bash
python -m bench.compare \
  --baseline reports/old-rescored.json \
  --current reports/new-rescored.json \
  --out reports/common.json \
  --out-md reports/common.md
```

- 按 `(case_id, run_idx)` 配对，不把带实验 fingerprint 的 run_id 当配对键。
- 比较共同案例的指标；新增、移除与重复次数差异独立列出。新增 17-GT 文档案例不会进入共同样本 delta。
- 共同案例必须有一致的定义/GT、实际快照及 diff、metric version、matching contract、截断策略；R2 另核对 natural/seeded 模式。
- PR macro recall 先平均同 PR 的 repeats 再平均 PR；micro recall 按 GT 数加权，两者同时报告。
- 延迟使用共同观测配对，报告 P50/P90 与逐对比率；单 case-run 耗时求和不称为 batch wall time。模型、并发和其他执行参数并列，差值不是单变量因果证明。
- 缺证明默认拒绝。`--allow-unverified` 仅列 common/added/removed 和缺失原因，质量/延迟 delta 为 null，不会猜测 repeat index 或快照。
- 原 `bench.report --baseline` 继续要求同一完整样本与 repeat 清单；新命令没有放松旧 A/B 保护。

## 回归边界

新增测试使用确定性 fixture、真实归档意见文本和 mock judge，覆盖跨文件锚点、错配纠正、裁决绑定、R2 身份/状态反例、17-GT cohort 偏差、未知门禁及归档完整性。历史 runtime 用锁定文件验证。没有用这些测试声称新 prompt/模型获得更高真实召回，也没有运行目标 PR 的 NPU 代码。

生产评审架构中的候选处置、定向 Verifier、线程并发、waiver 合并等改进属于 `vllm-ascend`；本 PR 改的是衡量它们的 benchmark。
