# vLLM Ascend AI Review Benchmark (`v0.2`)

面向 `vllm-project/vllm-ascend` 灰度阶段 **AI Code Review**（`.github/workflows/ai_review.yml` / `.github/workflows/scripts/ai_review.py`）的离线评测基准数据集与自动化评测工具包。

> **核心设计原则**
> 1. **零线上偏差**：离线 `runner.py` 直接 `import` 复用目标仓库的 `.github/workflows/scripts/ai_review.py`（`build_prompt`、`resolve_domains`、`parse_result`、`merge_findings`、`State.decide`），并使用基于 `git archive` 的隔离临时目录严格按历史 `base_sha` / `head_sha` 还原代码快照（零 `.git/worktrees` 污染，支持只读挂载与并行评测），防止时间穿越与数据泄露。
> 2. **证据锚定与静态可判定性**：所有正样本 Ground Truth 均来自真实历史 PR（人类 Maintainer Review 评论 + 后续修复 diff、合入后 Revert/Regression PR、以及灰度实测记录），且每条缺陷均经过“仅凭 diff + 仓库代码 + checklist 即可静态判定”的严格筛选，剔除依赖实机 NPU 才能暴露的动态硬件问题。
> 3. **4 层量化评判体系**：覆盖协议与工程底线（Layer 1）、Finding 精准度/分层召回/定级偏移（Layer 2）、PR 级误拦截率与信噪比（Layer 3）、以及多轮 `/ai-review` 修复验证能力（Layer 4）。

---

## 数据集概览（`v0.2.0`）

- **总规模**：**49 个独立历史 PR**（均完成 commit 可达性、`domains.yaml` 映射、diff 行号锚点、`build_prompt()` 渲染零报错校验）
- **Ground Truth 缺陷数**：**92 条**（`MUST-FIX` 49 / `SHOULD-FIX` 37 / `NIT` 6；Checklist 显性规则 46 条 / 通用正确性 `general` 46 条——经 `v0.2.0` 深度静态排雷回写，从 `v0.1.0` 的 67 条增至 92 条，并修复 `pr-22426`、`pr-22629`、`pr-21675`、`pr-23538`、`pr-23614` 等多轮/行号真值偏差）
- **多轮闭环用例**：**26 个**含 `followup_round`（涵盖常规全修复验证、部分修复 `pr-21953`/`pr-22629`/`pr-21934`/`pr-23045`、以及反敷衍验证 `pr-23538`/`pr-22426`）
- **已知误报陷阱**：在灰度实测与大 diff 边界用例中标注了维护者实际否决的 `known_false_positives`
- **多 Agent 持续清洗池**：[audit/candidate_findings.yaml](./audit/candidate_findings.yaml) 已标记 33 条 `APPLIED_IN_V020`（已回写）与 21 条 `PENDING_MULTI_AGENT`（偏规则口径/中置信度条目），可直接接入你的多 Agent 投票清洗流水线向 `v0.3.0` 迭代。

| 按样本来源 (`source_type`) | 数量 | 说明 |
|---|---:|---|
| `review_caught` | 22 | 历史人类 Reviewer 指出缺陷且作者后续 commit 实际修复（回退至修复前 commit 评测） |
| `clean_control` | 10 | 跨全部领域筛选的干净负样本对照组（检验 Clean PR 误拦截率与 Noise/PR） |
| `escaped_bug` | 9 | 合入后被 Revert 或后续 BugFix PR 修复的线上逃逸缺陷（含跨文件契约失效） |
| `gray_release` | 6 | 真实 `ai-review` 灰度 PR（含多轮状态演进与真实维护者反馈校验） |
| `edge_case` | 2 | 超过 80k 字符截断阈值的大 diff PR（`pr-23221` 105KB、`pr-24063` 336KB），检验截断诚实度 |

| 按主领域 (`primary_domain`) | 数量 | 覆盖范围 |
|---|---:|---|
| `model-execution` | 10 | L2 checklist（MLA/Attention、ACLGraph、KV Cache、NPU 同步热点等） |
| `ci` | 8 | L2 checklist（GitHub Workflows、测试门禁、AisBench/CI 脚本） |
| `speculative-decoding` | 7 | L2 checklist（MTP/Eagle 投机解码、draft/proposer、并行约束） |
| `doc-quality` | 5 | L2 checklist（文档一致性、Docker 命令规范、链接与术语质量） |
| `patch` | 4 | L2 checklist（monkey-patch 生命周期、upstream 对齐与回归边界） |
| `distributed` | 4 | L1-only（KV Transfer、Weight Transfer、EP/CP/DP 分布式通信） |
| `ops` | 3 | L1-only（Triton/AscendC 自定义算子、shape/stride 边界） |
| `quantization` | 3 | L1-only（W8A8/MXFP/动态量化、缩放因子与配置兼容） |
| `release-note` | 3 | L2 checklist（`release_notes/fragments/<PR>.yaml` 缺失与格式规范） |
| `models` | 2 | L1-only（模型注册表与模型适配层） |

详细逐条证据与审核说明见 [ANNOTATION_AUDIT.md](./ANNOTATION_AUDIT.md) 与 [dataset/manifest.yaml](./dataset/manifest.yaml)。

---

## 目录结构

```text
ai-review-benchmark/
├── README.md                     # 本文档（评判标准、数据集概览、使用指南与 A/B 对比工作流）
├── ANNOTATION_AUDIT.md           # 全部 49 个 Case 的浓缩人工终审表（含历史证据链接与静态判定理由）
├── DEEP_AUDIT_REPORT.md          # 全量 49 PR 深度静态排雷报告（P0 干净样本复核 / P1-P2 漏标候选 / P3 标注修订）
├── audit/
│   └── candidate_findings.yaml   # 机器可读候选缺陷与修订池（含 `multi_agent_votes: []`，供多 Agent 清洗流水线接入）
├── pytest.ini                    # 工具包自测配置
├── dataset/
│   ├── manifest.yaml             # 数据集统计清单（按来源/领域/严重度/多轮分布）
│   └── cases/                    # 每个 PR 快照一份 YAML（仅存 SHA 与 GT，不存大段源码）
│       └── pr-*.yaml
├── bench/
│   ├── schema.py                 # 强类型数据结构与 YAML 读写/校验
│   ├── git_utils.py              # git archive 只读快照还原、unified diff 行号解析、规则库加载
│   ├── validate_dataset.py       # 零 LLM 成本数据集完整性体检
│   ├── runner.py                 # 离线重放引擎（支持 dsh / 自定义 CLI / mock；支持单轮 + 多轮 + 断点续跑）
│   ├── scorer.py                 # 4 层双轨打分器（确定性规则 + 启发式 / LLM-as-a-Judge + 人工回补覆盖）
│   ├── report.py                 # Markdown 报告、A/B 基线对比 Diff、Unmatched Bonus-TP 复核表导出
│   └── mine_candidates.py        # 历史 PR 挖掘脚本（便于后续持续扩充 benchmark）
├── templates/
│   └── ai_review_benchmark.yml   # 可选 GitHub Actions 手动触发 workflow 模板（复用线上容器与 Secrets）
└── tests/
    └── test_bench.py             # 工具包单元测试
```

---

## 评判标准总览（4 层指标）

| 层级 | 核心指标 | 含义与关注重点 |
|---|---|---|
| **Layer 1 · 协议底线** | Schema 合规率、Inline 行号有效率、Rule 引用真实率、截断诚实率、P95 时延 | 保证不触发 `parse_result()` 崩溃、不触发 GitHub 422 锚点失败、不编造不存在的规则 ID、超 80k diff 时诚实设置 `coverage_complete: false` |
| **Layer 2 · Finding 质量** | **`MUST-FIX` Precision**（北极星）、Actionable Rate、`MUST-FIX` Recall、Checklist Recall、General Bug Recall、定级漂移（Over/Under-blocking） | 因为只有 `MUST-FIX` 会阻断 `ai-review-passed`，`MUST-FIX` 精准率直接决定维护者信任度；同时拆分检验显性规则遵守与通用正确性缺陷捕获 |
| **Layer 3 · PR 决策体验** | **Clean PR False Block Rate（干净 PR 误拦截率）**、Buggy PR Catch Rate、Noise/PR | 衡量真实研发体验：干净 PR 被误打 `MUST-FIX` 的比例越低越好，每 PR 无效评论控制在可接受区间 |
| **Layer 4 · 多轮闭环** | Fix Verification Accuracy、False Resolve Rate（抗敷衍）、False Keep-Open Rate | 面向有 `followup_round` 的多轮用例，默认采用 Seeded Round-2 解耦“首轮召回”与“次轮修复验证准确率”（也支持 `--natural-followup` 端到端串联） |

### 参考灰度准出门槛（供团队对齐）

| 阶段 | `MUST-FIX` Precision | Clean PR False Block Rate | `MUST-FIX` Recall | 协议/定位合规率 | Noise / PR |
|---|---:|---:|---:|---:|---:|
| **扩大灰度（半开放）** | ≥ 75% | ≤ 15% | ≥ 50% | ≥ 98% | ≤ 1.5 |
| **全量推广 / 默认推荐** | ≥ 85% | ≤ 8% | ≥ 65% | ≥ 99% | ≤ 0.8 |

---

## 快速使用指南

以下命令假设你在本目录（`ai-review-benchmark/`）下执行，且本地存在 `vllm-ascend` 仓库（示例路径 `/Users/user/work/MrZ20/vllm-ascend`，Python 环境可使用该仓库的 `.venv/bin/python`）。

### 1. 零成本体检数据集（无需 LLM / 无需网络）

验证全部 Case 的 Schema、git commit 可达性、`domains.yaml` 映射、GT 行号与规则 ID 合法性、以及 `ai_review.build_prompt()` 渲染：

```bash
REPO=/Users/user/work/MrZ20/vllm-ascend
PY=$REPO/.venv/bin/python

$PY -m bench.validate_dataset --repo "$REPO" --cases-dir dataset/cases
```

运行工具包自身单元测试：

```bash
$REPO/.venv/bin/pytest -sv
```

### 2. 离线跑测（两种方式）

#### 方式 A：在 GitHub Actions 里复用线上 `dsh` 容器与 Secrets（推荐）
将 `templates/ai_review_benchmark.yml` 放到目标分支的 `.github/workflows/`，按模板注释将本目录放至 `tools/ai_review_bench/`，在 Actions 页面手动点击 **Run workflow** 即可使用与线上完全一致的 `quay.io/ascend-ci/vllm-ascend:ai-review` 镜像、`AI_REVIEW_KEY`、`AI_REVIEW_API` 及 `DOC_QUALITY_TOKEN` 跑完全集并产出报告 Artifact。

#### 方式 B：本地离线执行（配置 `dsh` 或任意 CLI Agent）

```bash
# 使用 dsh（与线上 ai_review.yml 相同环境变量）
export AI_REVIEW_API="https://..."
export AI_REVIEW_KEY="sk-..."
export AI_REVIEW_MODEL="deepseek-v4.1-flash"
export AI_REVIEW_DSH_CMD="dsh --profile headless"

$PY -m bench.runner \
  --repo "$REPO" \
  --cases-dir dataset/cases \
  --out-dir runs/v01-deepseek-v4.1-flash \
  --engine dsh \
  --resume
```

常用参数：
- `--kb-repo /path/to/branch`：指定待测 `.github/agent-review/` 规则库所在仓库/分支，便于对同一数据集做**改 checklist / 改 prompt 的严格 A/B 对比**；
- `--domains model-execution speculative-decoding`：仅跑指定领域；
- `--engine cmd --cmd "your-agent-cli"`：接入任意从 stdin 读 prompt、stdout 输出 JSON 的自定义评测引擎；
- `--repeats 3`：多次重跑评估模型方差；
- `--engine mock --mock-mode perfect`：不调用 LLM 的全链路干跑自检。

### 3. 打分、生成报告与 Bonus-TP 回补

```bash
# 1) 语义打分（推荐固定独立强模型作为 LLM-as-a-Judge；也可用 --matcher heuristic 快速初筛）
export BENCH_JUDGE_API="https://..."
export BENCH_JUDGE_KEY="sk-..."
export BENCH_JUDGE_MODEL="your-judge-model"

$PY -m bench.scorer \
  --repo "$REPO" \
  --cases-dir dataset/cases \
  --runs-dir runs/v01-deepseek-v4.1-flash \
  --out reports/v01-scored.json \
  --matcher llm-judge

# 2) 生成 Markdown 汇总报告 + Unmatched Findings 复核清单
$PY -m bench.report \
  --scored reports/v01-scored.json \
  --out-md reports/v01-report.md \
  --out-unmatched reports/v01-unmatched.md
```

**首跑后的 Bonus-TP 回补（v0.2 → v0.3 校准）**：
1. 打开 `reports/v01-unmatched.md`，快速浏览 AI 报出但未命中初始 GT 的条目；
2. 若发现历史人类 reviewer 漏看但 AI 抓对了的真实问题，写入 `overrides.yaml`（格式：`pr-23020: {"2": "BONUS_TP"}`）并回补到 `dataset/cases/pr-23020.yaml`；
3. 重新执行 `scorer.py --human-overrides overrides.yaml`，即可获得精确的 Precision；
4. 后续版本迭代（例如改了某条 L2 checklist 或更换模型）时，运行 `report.py --scored reports/v02-scored.json --baseline reports/v01-scored.json` 即可直接输出 **vs Baseline 增量对比表**。
