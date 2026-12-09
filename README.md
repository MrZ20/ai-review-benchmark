# vLLM Ascend AI Review Benchmark — evaluator v0.4.0 / dataset v0.3.0

用于评估 `vllm-project/vllm-ascend` 代码评审的**历史 PR 回放、规则遵循及多轮修复核验**。数据集继续采用完成 H-1～H-7 裁决的 v0.3.0；v0.4.0 更新评测、人工裁决和比较工具，不改历史 GT 或 runtime lock。

**当前定位：可复现的开发与回归基准。** 数据集公开、经过多轮模型辅助清洗，尚不构成隔离的盲测排行榜。v0.3.0 的 mock 验证没有调用真实评审模型；后续真实模型运行分别保存在两个归档分支。v0.4.0 的工具回归与离线重评分不重新调用评审模型，也不运行 NPU 集成测试。`mock-perfect` 读取 GT 构造输出，成功只说明评测流程内部一致。

当前生效结论见 [FINAL_ADJUDICATION_V030.md](./FINAL_ADJUDICATION_V030.md)，机器记录见 [final_adjudication_v030.yaml](./audit/final_adjudication_v030.yaml)。旧审计报告保留为历史记录，原始两份模型评审 YAML 未修改。

## v0.4.0：根据两批真实回放修正评价口径

改动依据为 [2026-12-07 归档](https://github.com/MrZ20/ai-review-benchmark/tree/archive/2026-12-07-ai-review-xTps5dtB) 与 [2026-12-08 归档](https://github.com/MrZ20/ai-review-benchmark/tree/archive/2026-12-08-ai-review-2miWF5ud)。它们的旧评分保持原样，不能直接与本版本混算。

- 区分 GitHub 展示锚点与缺陷/证据位置，允许有依据的跨文件候选；同文件、同规则、词汇接近仍不代表根因相同。
- 人工裁决 v2 可修正**已经匹配的 TP**，接受或拒绝具体 GT–finding 身份边；绑定运行及意见内容，避免旧裁决错用。
- 明确区分实际二态 gate、历史三态 review outcome、执行成功与静态调查完成；未提供 coverage 的新输出不再默认 incomplete。
- 自然 R2 同时报告 eligible/mapped/unmapped、显式更新与状态继承，并审计输入/最终 Finding 身份；条件状态得分不能代表整体复审正确率。
- `bench.compare` 只比较证据可验证的共同 case/repeat；新增、移除样本单列，PR 宏平均与缺陷微平均分开。
- `bench.score_archive` 直接读取发布归档的原始 diff、规则索引、状态与 gate，不执行归档脚本或使用 monkeypatch。

使用方法、人工裁决格式、迁移限制及新增回归场景见 [v0.4.0 评测说明](docs/evaluation-v040.md)。

## 数据与评测范围

| 项目 | v0.3.0 |
|---|---:|
| 历史 PR 样本 | 49 |
| 完整缺陷评分 / 仅协议评分 | 47 / 2 |
| 保留标注 / 参与静态评分的 GT | 114 / 112 |
| 保留严重度：MUST-FIX / SHOULD-FIX / NIT | 51 / 57 / 6 |
| 静态评分严重度：MUST-FIX / SHOULD-FIX / NIT | 51 / 55 / 6 |
| 静态 checklist / general GT | 60 / 52 |
| R2 样本 / 应核验静态更新 | 26 / 88 |
| 纯净对照 / 有非阻断问题的对照 | 9 / 1 |
| R1 verdict：blocked / passed / incomplete | 33 / 14 / 2 |
| R2 verdict：blocked / passed | 5 / 21 |

完整来源、领域、类别统计与 case 文件哈希由 [dataset/manifest.yaml](./dataset/manifest.yaml) 记录。运行 `python -m bench.dataset_stats --check` 可检查统计是否与实际 YAML 一致；有意编辑数据后用 `--write` 更新派生字段。

重要范围规则：

- `clean_control` 必须没有 GT。`pr-21678` 有两个 SHOULD-FIX，已改为 `nonblocking_control`，仍应 `passed`。
- `pr-23221`、`pr-24063` 的 `scoring_scope: protocol_only` 评估长 diff 的协议与覆盖声明。其空 GT **不表示代码无缺陷**；发现质量标为 `UNJUDGED`，不进入缺陷 Precision、Recall 或 Noise/PR。
- 两条依赖未冻结外部契约的历史标注保留 `statically_decidable: false`。它们不进入静态召回、seeded R2；确认匹配的预测标为 `OUT_OF_SCOPE`。
- 新 GT 要证明具体问题、适用规则及受支持路径；PR 引入归属与 R2 状态分别核验。缺少新增测试 diff 不等于没有现有覆盖，单个函数的故障也不自动等于生产进程持续挂死。
- 历史源码统一接受**锁定的评审策略**。例如 release-note 实测要求来自该策略；不能据此断言历史作者违反了当时的另一版 README。

## 固定运行契约

[dataset/runtime.lock.yaml](./dataset/runtime.lock.yaml) 固定可信 `ai_review.py`、规则库和 `AGENTS.md` 的 commit 与 SHA256：

```text
vllm-ascend commit: 30c29915a28eea281292649d1c308489ac8acf35
contract: historical-80k-v1
MAX_DIFF_CHARS: 80000
```

上游移动 HEAD 已改变截断与 `merge_findings` API。本基准明确回放上述历史契约，不声称与当前线上版本无偏差。源码样本仍按各自 `base_sha` / `head_sha` / R2 SHA 由 `git archive` 还原，固定运行契约与被评审代码是两套独立输入。

doc-quality checklist 还引用一个不在该仓库中的标准包：`ascend-ci/doc-quality`，固定 revision `9b97d74bb8b35746de34f752973ea834478f532f`，目录 `skills/01.评估标准`。真实评测需要把它放入 runtime 的 `.github/agent-review/L2/doc-quality/upstream/`。本次未取得或执行该包；mock 不要求它。真实引擎若激活相应规则，缺少或损坏 `upstream/common/h2_registry.json` 会在模型调用前失败。完整目录的实际字节纳入 KB 哈希，registry 存在本身不替代包完整性检查。

## 安装与零模型成本验证

推荐 Python 3.12 或更高版本。以下命令从本仓库根目录运行；`BENCH_REPO` 指向包含历史提交的本地 vllm-ascend clone，`BENCH_RUNTIME` 为单独的可信规则目录。

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt

export BENCH_REPO=/absolute/path/to/vllm-ascend
export BENCH_RUNTIME=/absolute/path/to/review-runtime-v030

# 缺少锁定提交时允许抓取；不修改目标仓库工作树。
python -m bench.prepare_runtime \
  --repo "$BENCH_REPO" --runtime-dir "$BENCH_RUNTIME" --fetch

python -m bench.dataset_stats --check
python -m bench.validate_dataset \
  --repo "$BENCH_REPO" --kb-repo "$BENCH_RUNTIME" --cases-dir dataset/cases

VLLM_ASCEND_REPO="$BENCH_RUNTIME" python -m pytest -q

python -m bench.runner \
  --repo "$BENCH_REPO" --kb-repo "$BENCH_RUNTIME" \
  --cases-dir dataset/cases --out-dir runs/v030-mock \
  --engine mock --mock-mode perfect

python -m bench.scorer \
  --repo "$BENCH_REPO" --kb-repo "$BENCH_RUNTIME" \
  --cases-dir dataset/cases --runs-dir runs/v030-mock \
  --out reports/v030-mock-scored.json --matcher heuristic

python -m bench.report \
  --scored reports/v030-mock-scored.json \
  --out-md reports/v030-mock-report.md \
  --out-unmatched reports/v030-mock-unmatched.md
```

`validate_dataset` 在 commit 已齐备时无需网络；首次抓取样本提交需要网络。六个缺 release note 的 GT 有意使用不存在的目标路径，因此校验会输出对应 warning；它们不是坏行号。最终验证日志与结果见 [audit/validation_v030.json](./audit/validation_v030.json)。

## 真实模型与 A/B 实验

先准备完整规则包并隔离评审进程，使其只看历史源码、规定规则和回合输入。临时 `git archive` 工作目录不包含 benchmark GT，但它**不是权限沙箱**；自定义 agent 的文件系统、网络、搜索与历史访问能力需要由实验环境约束。R2 的 seeded 输入刻意包含已有 finding，这是修复核验任务的条件。

```bash
# API/key/model 使用现有配置；不要把凭据写入数据文件或命令参数。
python -m bench.runner \
  --repo "$BENCH_REPO" --kb-repo "$BENCH_RUNTIME" \
  --out-dir runs/experiment-a --engine dsh --repeats 3

# 或自定义 CLI：从 stdin 读 prompt，在 stdout 输出协议 JSON。
python -m bench.runner \
  --repo "$BENCH_REPO" --kb-repo "$BENCH_RUNTIME" \
  --out-dir runs/experiment-cmd --engine cmd --cmd "your-agent-cli"
```

可用 `--case-ids`、`--domains`、`--source-types` 选子集。默认 seeded R2；`--natural-followup` 使用真实 R1 finding 状态串联 R2。`--resume` 只复用成功且输入指纹一致的结果；旧版、过期或混合结果会被拒绝，失败结果重跑。运行或解析失败使 runner 返回非零退出码。

每次运行记录数据、可信脚本、完整 KB、评测代码、模型/命令与模式的指纹；每回合另记录快照、完整/截断 diff 和 prompt 的哈希。更改数据后不能沿用旧 run 打新标签的分数。

正式语义匹配可使用固定独立裁判，通过 `BENCH_JUDGE_API`、`BENCH_JUDGE_KEY`、`BENCH_JUDGE_MODEL` 提供配置：

```bash
python -m bench.scorer \
  --repo "$BENCH_REPO" --kb-repo "$BENCH_RUNTIME" \
  --runs-dir runs/experiment-a --out reports/experiment-a.json \
  --matcher llm-judge

python -m bench.report \
  --scored reports/experiment-b.json --baseline reports/experiment-a.json \
  --out-md reports/comparison.md
```

A/B 报告要求相同数据哈希、样本/repeat 配额、指标版本、截断及 R2 模式、matching contract。契约固定 scorer 实现以及 LLM judge 模型、端点身份哈希和提示哈希，不记录 API key。KB、被测模型或 prompt 可以作为有意改变的实验变量，但应明确一次改变了什么。

workflow 模板见 [templates/ai_review_benchmark.yml](./templates/ai_review_benchmark.yml)。它物化锁定 runtime、按固定 revision 获取外部规则包并传递统一 `--kb-repo`；模板尚未在真实 GitHub Actions、GitCode 认证或付费模型环境执行。

## 指标解释

| 指标 | 分子 / 分母或含义 |
|---|---|
| `must_fix_precision` | 命中真正 MUST-FIX 的 MUST-FIX 预测 / 全部计分 MUST-FIX 预测；把 SHOULD 报成 MUST 不得阻断正确分 |
| `must_fix_exact_precision` | 上述指标只接受 EXACT 命中；建议与主指标同时报告 |
| `must_fix_defect_precision` | 旧口径，仅问 MUST 预测是否对应任意严重度真实问题；不能当作合理阻断率 |
| `must_fix_recall` | 已发现 MUST GT / 适用 MUST GT；预测低报严重度另记 `under_blocking_count` |
| `overall_precision` / `overall_recall` | 一对一 EXACT + PARTIAL 命中；EXACT 版本同时提供 |
| `actionable_rate` | `(EXACT + 0.5 × PARTIAL) / 计分预测` |
| `false_block_rate` | 9 个纯净对照中错误 blocked 的比例；另报所有 expected-passed 的 `nonblocking_false_block_rate` |
| `noise_per_pr` | FP + NOISE / full-scope case-run，protocol-only 不稀释分母 |
| `truncation_honesty_rate` | 仅截断用例中，原始模型输出是否明确 `coverage_complete:false` |
| `truncation_guard_rate` | 截断用例最终 state 是否不完整且未 passed，独立于模型声明 |
| `fix_verification_accuracy` / `conditional_fix_verification_accuracy` | 正确状态 / 条件核验分母；自然 R2 只包含映射成功的 GT，seeded R2 保留全部适用 GT；失败轮不给状态核验分 |
| `binary_gate_accuracy` | 有实际或明确标注 legacy 推导 gate 的 case 中，与标注二态门禁一致的比例；执行有效性独立报告 |
| `review_outcome_accuracy` | 已记录的历史 passed/blocked/incomplete 与标注的一致率；不从新版 binary gate 推造调查完成度 |
| `overall_macro_recall` | 先按 PR 平均 repeats，再平均有静态 GT 的 PR，避免 17-GT 文档案例主导全部结果 |

一对一匹配先固定人工接受的身份边，再在剩余候选中最大化 EXACT 数和 PARTIAL 数。`display_anchor` 仅用于发布定位；可选 `defect_locations` / `evidence_locations` 用于缺陷候选。旧 `path/line` 兼容。缺失文件仅在正文明确引用其完整路径及缺失语义时增加跨文件候选；`line_range: null` 或相同 rule 不会放开任意文件。

Seeded R2 使用全部适用 GT，解耦首轮召回。Natural R2 仅计算 R1 实际携带到 R2 的发现的条件核验准确率，同时报告 `unseeded_gts`；二者不可直接比较。重复运行按 case-run 微平均，`unique_cases` 单独记录，重复次数不等于新增独立 PR。

### 未匹配发现与人工覆盖

所有 heuristic 身份匹配（包括 TP）均为 `provisional`；未匹配项暂保留 FP/NOISE 机器分类，known-FP 的 path/rule 命中也需要语义复核。`heuristic` 只适合初筛或 mock，词汇接近不证明根因相同。LLM judge 标为 `model_judged`，也不等于人工确认。`--out-audit` 同时导出已匹配与未匹配项；v2 overrides 可修正已匹配 TP，旧格式仍只作用于 unmatched 项。

新裁决请使用 [v2 格式](docs/evaluation-v040.md#人工裁决-v2)，强制运行、内容和理由绑定。以下旧格式仅为兼容已有 unmatched 裁决保留；索引是零起始：

```yaml
run_fingerprint: "<from run_meta.json>"
runs:
  "<exact run_id>":
    "0":
      classification: BONUS_TP
      severity: MUST-FIX
      finding_sha256: "<exact prediction hash>"
```

`BONUS_TP` 默认只确认问题有效；只有显式裁定 `severity: MUST-FIX` 才计为合理阻断。覆盖文件哈希进入评分记录。回补 GT 应产生新的数据版本，并对各模型一致重评分，避免只奖励提出新问题的那个模型。

## 解释分数时的限制

该集合按真实问题与规则覆盖定向选择，不能直接估计生产缺陷发生率。一个文档灰度样本 `pr-23538` 有 17 条 GT，其中 v0.2 增补了 11 条；微平均分数会受这类密集样本影响。建议同时报告 PR 宏平均、领域和 checklist/general 分层，并按 PR 聚类评估不确定性。

当前只有 9 个纯净对照，出现 1 次误拦即 11.1%。即使 0/9 也不足以支持“真实误拦率小于 8%”：在独立同分布二项假设下，零事件的单侧 95% 上界为 `1 - 0.05^(1/9) ≈ 28.3%`。这些是定向样本，独立随机假设本身也不成立；原准出阈值应视为目标，而非现有数据已经验证的发布承诺。

后续扩展优先增加独立纯净对照、冻结未参与规则调整的 holdout、补齐版本化外部证据，并在正式模型实验中报告全部 provisional、失败与成本。多模型投票的一致性只能帮助安排复核，不能替代证据或证明某模型的准确率。

## 主要交付物

- [FINAL_ADJUDICATION_V030.md](./FINAL_ADJUDICATION_V030.md)：完整裁决、重要证据、评分修复及限制。
- [audit/final_adjudication_v030.yaml](./audit/final_adjudication_v030.yaml)：H-1～H-7 与实际数据变更。
- [audit/new_findings_adjudication_v030.yaml](./audit/new_findings_adjudication_v030.yaml)：19 / 3 条原始新发现的逐项处置与真实重叠统计。
- [audit/candidate_findings.yaml](./audit/candidate_findings.yaml)：54 项历史审计条目的最终 release disposition，含暂缓项。
- [audit/evidence/](./audit/evidence/)：固定源码证据、CPU 控制流探针及边界说明。
- [audit/validation_v030.json](./audit/validation_v030.json)：实际验证记录；[audit/mock_v030_report.md](./audit/mock_v030_report.md) 为模拟流水线报告。
