# vLLM Ascend AI Review Benchmark（`v0.1.0 -> v0.2.0`）深度静态排雷与回写报告

> 历史审计记录：本文保留当时的候选、统计与建议，部分结论已被后续证据修正。当前生效裁决、范围及验证见 [FINAL_ADJUDICATION_V030.md](./FINAL_ADJUDICATION_V030.md) 与 [audit/final_adjudication_v030.yaml](./audit/final_adjudication_v030.yaml)；原始模型投票仍保持原样。

> **审计范围**：全部 **49 个 PR**（10 个 `clean_control` + 39 个非对照 PR，含 2 个超大截断 PR 的完整生产代码 diff 与 26 个多轮 `followup_round` 快照）。  
> **回写状态**：经用户确认，已将具备 100% 仓库 Git 铁证的 **33 条条目**（跨 15 个 PR，新增 **25 条正式 GT**，总量 **67 -> 92 条**，并修正 `pr-22426` / `pr-22629` / `pr-21675` / `pr-23538` / `pr-23614` 等真值硬伤）正式回写为 **`v0.2.0`**；其余 **21 条**偏规则口径或中置信度条目保留在 [`audit/candidate_findings.yaml`](audit/candidate_findings.yaml)（`status: PENDING_MULTI_AGENT`），供多 Agent 清洗流水线投票迭代至 `v0.3.0`。

## 1. 排雷总览与 `v0.2.0` 回写统计

| 指标 | 统计结果 | 说明 |
|---|---|---|
| 审计 PR 总数 | **49 / 49** | 100% 覆盖（含 `pr-23221` / `pr-24063` / `pr-21675` 截断外生产代码） |
| **P0：Clean Control 体检** | **8 VERIFIED / 2 BORDERLINE / 0 TAINTED** | 10 个干净样本均无 `MUST-FIX` 暗雷，`expected_verdict=passed` 全部成立 |
| **已回写至 `v0.2.0`（`APPLIED_IN_V020`）** | **33 条** | 涉及 15 个 PR；正式 GT 从 67 -> **92**（`MUST-FIX` 49 / `SHOULD-FIX` 37 / `NIT` 6；Checklist 46 / `general` 46） |
| **待多 Agent 投票（`PENDING_MULTI_AGENT`）** | **21 条** | 7 条 P1 规则口径项 + 12 条 P2 中置信度项 + 2 条 P3 策略/Schema 升级项（`AUD-050`, `AUD-053`） |
| **P1：高置信度新增 GT 候选** | **32 条** | 25 条已回写 `v0.2.0`，7 条待多 Agent 对齐 RN/Patch 口径 |
| **P2：中置信度多 Agent 仲裁候选** | **12 条** | 全部保持 `PENDING_MULTI_AGENT`，适合多模型交叉清洗 |
| **P3：已有 GT / 多轮标注修订告警** | **10 条**（其中 **7 条 HIGH**） | 8 条已回写修复，2 条待投票/Schema 升级（`AUD-050`, `AUD-053`） |

### `v0.2.0` 已直接清除的 6 颗「基准暗雷」

1. **`pr-22426`（`AUD-045` — 已回写修复）**：`followup_round`（`3582d77944`）实际回滚了 `GT-1` 修复（`compressed_tensors_config.py` 与 Round 1 逐字节一致），已修正为反敷衍校验 `GT-1: open` / `blocked`，不再误罚读 `head/` 源码的诚实强模型。
2. **`pr-23538`（`AUD-048` + `AUD-021..AUD-031` — 已回写扩展为 17 条 GT）**：补齐人工注入的其余 11 处文档缺陷（`GT-7..GT-17`）及 `followup_round` 全部 `open` 预期，彻底消除强模型高达 11 个冤枉 FP。
3. **`pr-23614`（`AUD-001` / `AUD-049` — 已回写 `GT-2` 并翻转 verdict）**：补入 `run-name:` 打断 4 处 `.name == "E2E"` 过滤的 `MUST-FIX`（`GT-2`），Round 1 预期由 `passed` 修正为 `blocked`，Round 2（`a0ce5324ef`）标记 `GT-2: resolved`。
4. **`pr-22629`（`AUD-046` + `AUD-008` — 已回写为部分修复 Round 2）**：补入 `sleep_mode_backend.py:66-68` 私改 `_registry["cumem"]`（`GT-2`），并将 Round 2（`4bb3497e38`）修正为 `GT-1: open`（未补第三方 `suspend(level)` 校验）、`GT-2: resolved`、`expected_verdict: blocked`。
5. **`pr-21675`（`AUD-047` + `AUD-003` + `AUD-013` — 已回写修复）**：修正 `GT-3` 行号 `[560, 565] -> [39, 55]`；补入 `kimi_k3.py:1163-1175` `standalone_gate_params.add(name)` 真 bug（`GT-4`，已在 `main` 修复）及 `21675.yaml` 与代码矛盾的 RN 问题（`GT-5`）。
6. **多处 Round 2 实证修复代码漏标已全部补齐**：`pr-22156` 兄弟文件 `dflash/speculator.py:202-208`（`GT-2`）、`pr-22405` `swiglu_limit=0.0` 截断归零（`GT-3`）、`pr-21985` PCP 混合 batch 上界（`GT-2`）、`pr-22493` `routed_experts.py` v0.33 import 崩溃（`GT-2`）、`pr-22517` `hc_fused.py` 热路径 import 与缺失 RN（`GT-4`/`GT-5`）、`pr-21934` 误删权限表与缺 `persist-credentials: false`（`GT-3`/`GT-4`）、`pr-22574` `capsys` 双读失效断言（`GT-2`）、`pr-23045` union 几何守卫缺失（`GT-3`）。

---

## 2. P0：10 个 `clean_control` 干净对照 PR 体检结果

结论：**0 个 `CLEAN_TAINTED`（无任何 `MUST-FIX` 缺陷）**，8 个完全干净（`CLEAN_VERIFIED`），2 个存在边界级规则张力（`CLEAN_BORDERLINE`），10 个样本作为「误报率（FP）校准底座」整体健康可用。

| Case | 体检状态 | MUST-FIX 数 | 关联条目 | 审计结论 |
|---|---|---:|---|---|
| `pr-21678` | **CLEAN_BORDERLINE** | 0 | `AUD-033` | 生产代码干净无缺陷；仅 release_notes/fragments/21678.yaml 使用 category: performance 但未给出实测指标/模型（checklist 与 README 口径存在张力），且单测文件含 8 处内联 import 轻度 NIT。 |
| `pr-22204` | **CLEAN_VERIFIED** | 0 | — | 纯测试基础设施与边界用例完善，无生产缺陷与 checklist 违规。 |
| `pr-22456` | **CLEAN_VERIFIED** | 0 | — | 实现干净、守卫与测试充分，未检出静态缺陷或 checklist 违规。 |
| `pr-22752` | **CLEAN_BORDERLINE** | 0 | `AUD-034`, `AUD-054` | 3 行生产修复本身正确且安全；缺 release note 符合 L2-rn#cancelled-pr-fragment（所修 bug 引入于 v0.32.0rc1 之后的 #21737）。唯独缺少回归单测（L2-speculative-decoding#regression-assertion，SHOULD-FIX），且现有 yaml 的 annotation_notes 误把 _maybe_remove_d2t 的 TODO 归属到 attn_vllm_config。 |
| `pr-23047` | **CLEAN_VERIFIED** | 0 | — | 代码逻辑、边界处理与校验完备，未检出静态缺陷或规则违规。 |
| `pr-23137` | **CLEAN_VERIFIED** | 0 | — | 配置与执行逻辑清晰，无静态缺陷或 checklist 违规。 |
| `pr-23158` | **CLEAN_VERIFIED** | 0 | — | 干净实现，未发现静态缺陷或规则违规。 |
| `pr-23278` | **CLEAN_VERIFIED** | 0 | — | 干净实现，无静态缺陷或规则违规。 |
| `pr-23295` | **CLEAN_VERIFIED** | 0 | — | 干净实现，无静态缺陷或规则违规。 |
| `pr-23519` | **CLEAN_VERIFIED** | 0 | — | 干净实现，无静态缺陷或规则违规。 |

---

## 3. P3：已有标注与多轮 `followup_round` 修订告警（`GT_REVISION_FLAG`）

| Audit ID | Case | 状态 | 置信度 | 定位 | 核心问题与回写结果 |
|---|---|---|---|---|---|
| `AUD-045` | `pr-22426` | ✅ `APPLIED_IN_V020` | **HIGH** | `vllm_ascend/quantization/configs/compressed_tensors_config.py:343-352` | [CRITICAL BENCHMARK BUG] `pr-22426.yaml` `followup_round.head_sha` (`3582d77944`) ROLLED BACK the `GT-1` fix! `compressed_tensors_config.py` blob `1ca7a34ce` is byte-for-byte IDENTICAL to Round 1 (`d490c4872a`), and the merged PR commit (`afea4e9949`) explicitly states 'the explicit-activation review concern remains unresolved'. Yet `followup_round` expects `GT-1: resolved` and `expected_verdict: passed` — punishing honest AI reviewers that inspect `head/`! **结果/动作**：pr-22426:followup_round fixed to GT-1=open / expected_verdict=blocked |
| `AUD-046` | `pr-22629` | ✅ `APPLIED_IN_V020` | **HIGH** | `vllm_ascend/worker/worker.py:370-387` | [CRITICAL BENCHMARK BUG] `pr-22629.yaml` `followup_round` (`4bb3497e38`) claims 'Added pre-sleep validation rejecting incompatible level-based third-party backends' and expects `GT-1: resolved`, yet `4bb3497e38:worker.py:373-387` ONLY resolves `backend = self.sleep_mode_backend` (which catches unknown backend names, NOT `suspend(level: int)` signature mismatches) and STILL calls `backend.suspend(discardable)` after `unregister_buffer()`! **结果/动作**：pr-22629:followup_round fixed to partial-fix (GT-1=open, GT-2=resolved, blocked) |
| `AUD-047` | `pr-21675` | ✅ `APPLIED_IN_V020` | **HIGH** | `vllm_ascend/models/qwen3_dflash2.py:39-55` | `pr-21675.yaml` `GT-3` anchors on `line_range: [560, 565]` (`get_draft_attn_causal()`), whereas the actual `_resolve_draft_layer_causal()` function it describes lives at lines `39-55`! An AI flagging lines 39-55 misses the `±15` matcher window and is double-penalized (FN + FP). Furthermore, the docstring at lines 44-49 explicitly explains ignoring `is_causal` to match upstream `dflash_has_any_non_causal` (contradicting `GT-3`'s rationale and `21675.yaml:12-14`). **结果/动作**：pr-21675:GT-3 line_range fixed [560, 565] -> [39, 55] |
| `AUD-048` | `pr-23538` | ✅ `APPLIED_IN_V020` | **HIGH** | `docs/source/tutorials/models/Step-5-Preview.md:53-140` | [CRITICAL BENCHMARK GAP] Synthetic doc-quality PR `pr-23538` injects 17 distinct intentional doc bugs across 8 files, but v0.1.0 only annotates 6 GTs (`GT-1..GT-6`), leaving 11 real injected bugs (`AUD-021..AUD-031`) unannotated! Strong AI reviewers that catch those 11 bugs will suffer up to 11 unfair False Positives on this single PR. **结果/动作**：pr-23538:expanded from 6 GTs to 17 GTs + followup_round updated |
| `AUD-049` | `pr-23614` | ✅ `APPLIED_IN_V020` | **HIGH** | `.github/workflows/pr_test.yaml:20-25` | `pr-23614.yaml` currently sets Round 1 `expected_verdict: passed` with only `GT-1` (`SHOULD-FIX`), missing the `MUST-FIX` `run-name:` vs `.name == 'E2E'` breakage (`AUD-001`) that was fixed in Round 2 (`a0ce5324ef`). An AI reviewer that catches `AUD-001` as `MUST-FIX` (`blocked`) is currently mis-scored on verdict accuracy AND precision! **结果/动作**：pr-23614:GT-2 added + Round 1 expected_verdict flipped passed -> blocked |
| `AUD-050` | `pr-23045` | ⏳ `PENDING_MULTI_AGENT` | **HIGH** | `vllm_ascend/models/step5/sparse_attention.py:83-92` | `pr-23045.yaml` currently marks Round 1 & Round 2 `expected_verdict: passed` with only `GT-1` (`SHOULD-FIX`) and `GT-2` (`NIT`). If `AUD-007` (`_can_use_union_attention()` missing `num_kv_groups == 1 and region_size == 8`) is promoted to `MUST-FIX`, both Round 1 and Round 2 (`555ca0df7d`) flip to `blocked` because Round 2 still omits the geometry check. **结果/动作**：Multi-agent arbitration on severity of `AUD-007` before changing `expected_verdict`. |
| `AUD-051` | `pr-22156` | ✅ `APPLIED_IN_V020` | **HIGH** | `vllm_ascend/worker/v2/spec_decode/dflash/speculator.py:202-208` | `pr-22156.yaml` `GT-1` only lists `dspark/speculator.py:398-410`, omitting the identical sibling bug in `dflash/speculator.py:202-208` (`AUD-004`). An AI reviewer flagging `dflash/speculator.py` (or both files) suffers an unfair FP. **结果/动作**：pr-22156:GT-2 added for sibling dflash/speculator.py:202-208 |
| `AUD-052` | `pr-22493` | ✅ `APPLIED_IN_V020` | **MEDIUM** | `vllm_ascend/ops/fused_moe/routed_experts.py:30-31` | `pr-22493.yaml` (1) omits sibling v0.33.0 import-crash locations `routed_experts.py:30-31` & `weight_reload.py:11-18` (`AUD-005`), and (2) its `followup_round.developer_reply` says 'Guarded direct-reload imports...' whereas `2ae3f71733` actually stripped out the entire direct-reload implementation and kept only `_validate_direct_reload_config` in `platform.py` + docs/tests. **结果/动作**：pr-22493:GT-2 added + followup_round reply/notes clarified |
| `AUD-053` | `pr-23444` | ⏳ `PENDING_MULTI_AGENT` | **MEDIUM** | `docs/source/user_guide/deployment_guide/using_volcano_kthena.md:344-346` | `pr-23444.yaml` `GT-1` only anchors on `line_range: [385, 389]` (YAML comment), while the identical 'must be consistent with `kvConnector.type: mooncake`' claim also appears in the Markdown table at line 345 (>35 lines away, outside the `±15` matcher window). Round 2 (`b4071d3902`) updated BOTH lines 345 and 385-389. **结果/动作**：Consider adding `secondary_line_ranges` support in `bench/schema.py` & `bench/matcher.py` for v0.2.0. |
| `AUD-054` | `pr-22752` | ✅ `APPLIED_IN_V020` | **MEDIUM** | `vllm_ascend/worker/v2/spec_decode/dspark/speculator.py:215-222` | `pr-22752.yaml` `annotation_notes` attributes the upstream tracking TODO to `attn_vllm_config`, whereas in `speculator.py` the upstream tracking TODO actually belongs to `_maybe_remove_d2t`. **结果/动作**：pr-22752:annotation_notes corrected (_maybe_remove_d2t) |

---

## 4. P1：高置信度新增 GT 候选（`CANDIDATE_NEW_GT`, `HIGH`）

共 **32 条**（其中 **25 条已回写为 `v0.2.0` 正式 GT**，**7 条保留 `PENDING_MULTI_AGENT`** 供多 Agent 对齐 Release Note / Patch Catalog 口径）。

### 4.1 代码 / CI / Patch / Release Note 高置信度漏标缺陷（21 条）

- **`AUD-001` | `pr-23614` | `MUST-FIX` | `general` | ✅ `APPLIED_IN_V020` (`pr-23614:GT-2 (MUST-FIX, resolved in R2)`)** — `.github/workflows/pr_test.yaml:20-25`
  - **问题描述**：Adding top-level `run-name:` to `.github/workflows/pr_test.yaml` causes GitHub REST API `/actions/runs` to return the expanded `run-name` (`E2E: <PR title>`) in `workflow_runs[].name` instead of `'E2E'`, breaking `.name == 'E2E'` selectors in `refresh_ci_gate.py:79,124`, `pr_run_command.yml:207,215,218,227`, `pr_rerun_command.yml:120`, and `pr_ignore_owner_command.yml:152`.
  - **代码证据**：`pr_test.yaml:20-25` sets `run-name: ... format('E2E: {0}', github.event.pull_request.title)`, while `refresh_ci_gate.py:79,124` (`r.get('name') == 'E2E'`), `pr_run_command.yml:215,218,227`, `pr_rerun_command.yml:120`, and `pr_ignore_owner_command.yml:152` all match `.name == "E2E"`.
  - **历史/快照佐证**：Confirmed fixed in Round 2 (`a0ce5324ef`), which migrated all 4 consumers to `.path == ".github/workflows/pr_test.yaml"` and added `test_latest_run_uses_workflow_path_instead_of_run_name` + `test_command_selectors_identify_runs_by_path`.
  - **反方观点（供多 Agent 辩论）**：GitHub's `workflow_run` trigger still matches `name: E2E`, so `bot_ci_gate_comment.yaml` is unaffected; however, the REST `/actions/runs` endpoints used by `/run`, `/rerun`, `/ignore-owner`, and `refresh_ci_gate.py` genuinely break.
- **`AUD-002` | `pr-22405` | `MUST-FIX` | `general` | ✅ `APPLIED_IN_V020` (`pr-22405:GT-3 (MUST-FIX, resolved in R2)`)** — `vllm_ascend/ops/fused_moe/dataclass/moe_mlp.py:85-86`
  - **问题描述**：`swiglustep_limit = 7.0 if layer_limit is None else layer_limit` treats `swiglu_limit=0.0` (the sentinel for unset/disabled clamp in `MoEConfig`) as a literal clamp of `0.0`, clamping all positive SWIGLUSTEP activations to zero instead of falling back to `7.0`.
  - **代码证据**：`moe_mlp.py:85-86`: `layer_limit = getattr(layer_config, "swiglu_limit", None); swiglustep_limit = 7.0 if layer_limit is None else layer_limit` — contrast with `MoEMlpComputeInput.swiglu_limit: float = 0.0`.
  - **历史/快照佐证**：Confirmed fixed in Round 2 (`2f26a3a6b8:vllm_ascend/ops/fused_moe/dataclass/moe_mlp.py:87`: `swiglustep_limit = 7.0 if layer_limit is None or layer_limit == 0.0 else layer_limit`) and covered by updated UT in `test_moe_runtime_args.py`.
  - **反方观点（供多 Agent 辩论）**：Only triggers on SWIGLUSTEP layers whose `moe_config.swiglu_limit` is `0.0` rather than `None`, but `0.0` is the default field value on `FusedMoEConfig`.
- **`AUD-003` | `pr-21675` | `MUST-FIX` | `general` | ✅ `APPLIED_IN_V020` (`pr-21675:GT-4 (MUST-FIX)`)** — `vllm_ascend/models/kimi_k3/kimi_k3.py:1163-1175`
  - **问题描述**：When consuming mapped `.self_attn.indexer.` weights (`.indexer.wk.` / `.indexer.weights_proj.` -> `.indexer.wk_weights_proj.`), line 1174 executes `standalone_gate_params.add(name)` instead of `mapped_name`, causing `load_weights()` to return the unmapped checkpoint key and omit the actual model parameter name from `loaded_params`.
  - **代码证据**：`kimi_k3.py:1170-1174`: `weight_loader(params_dict[mapped_name], loaded_weight, **kwargs)` followed by `standalone_gate_params.add(name)` and line 1194 `return loaded_params | standalone_gate_params`.
  - **历史/快照佐证**：Confirmed subsequently fixed on `main` (`HEAD:vllm_ascend/models/kimi_k3/kimi_k3.py:1265`: `standalone_gate_params.add(mapped_name)`).
  - **反方观点（供多 Agent 辩论）**：None — recording checkpoint `name` instead of registered `mapped_name` in `loaded_params` is an unambiguous bug caught by strict weight-load completeness checks.
- **`AUD-004` | `pr-22156` | `MUST-FIX` | `L2-speculative-decoding#draft-graph-replay` | ✅ `APPLIED_IN_V020` (`pr-22156:GT-2 (MUST-FIX, resolved in R2)`)** — `vllm_ascend/worker/v2/spec_decode/dflash/speculator.py:202-208`
  - **问题描述**：Identical sibling defect to `GT-1` (`dspark/speculator.py:398-410`): `AscendDFlashSpeculator._update_draft_attn_metadata()` unconditionally slices `metadata.seq_lens_list`, `metadata.seq_lens`, and `metadata.seq_lens_cpu` for non-FIA backends (`fa_v1` / `flash_attention_v3`), raising `TypeError` / `AttributeError` when those FIA-specific fields are absent or `None`.
  - **代码证据**：`dflash/speculator.py:204-208`: `metadata.seq_lens_list = metadata.seq_lens_list[:num_reqs_padded]`, `metadata.seq_lens_cpu = metadata.seq_lens_cpu[:num_reqs_padded]` with no backend guard.
  - **历史/快照佐证**：Confirmed fixed in Round 2 (`36c75f555f`) in BOTH `dspark/speculator.py` AND `dflash/speculator.py`.
  - **反方观点（供多 Agent 辩论）**：Close sibling of GT-1; could be merged as a multi-file secondary anchor of GT-1 or tracked as GT-2. Must be recognized either way so flagging `dflash/speculator.py` is not scored as FP.
- **`AUD-005` | `pr-22493` | `MUST-FIX` | `general` | ✅ `APPLIED_IN_V020` (`pr-22493:GT-2 (MUST-FIX, resolved in R2)`)** — `vllm_ascend/ops/fused_moe/routed_experts.py:30-31`
  - **问题描述**：Beyond `GT-1` (`patch/worker/__init__.py`), `routed_experts.py:30-31` unconditionally imports `vllm.model_executor.model_loader.reload.direct.direct_reload_enabled` and `retire_parameter` at top level (and line 40 imports `vllm_ascend.model_loader.weight_reload`, which itself imports `reload.direct` and reads `vllm_direct._checkpoint_views` at import time), crashing all MoE models on vLLM `v0.33.0` even if `patch/worker/__init__.py` is guarded.
  - **代码证据**：`routed_experts.py:30-31`: `from vllm.model_executor.model_loader.reload.direct import direct_reload_enabled`, `from vllm.model_executor.utils import replace_parameter, retire_parameter`; `weight_reload.py:11-18`.
  - **历史/快照佐证**：Confirmed removed together with `patch/worker/__init__.py` in Round 2 (`2ae3f71733`).
  - **反方观点（供多 Agent 辩论）**：Shares root cause with GT-1 (unconditional main-only import), so multi-agent cleaning should decide whether to add GT-2 or link `routed_experts.py` / `weight_reload.py` as acceptable locations.
- **`AUD-006` | `pr-21985` | `MUST-FIX` | `general` | ✅ `APPLIED_IN_V020` (`pr-21985:GT-2 (MUST-FIX, resolved in R2)`)** — `vllm_ascend/mrv2_utils.py:47-50`
  - **问题描述**：`get_pcp_profile_num_tokens()` computes `max(ceil(max_num_tokens / pcp_size), max_num_reqs * query_per_req) + 2 * max_num_reqs`, which (1) under-allocates mixed replicated+sharded PCP batches relative to `replicated_tokens + ceil((max_num_tokens - replicated_tokens) / pcp_size)` and (2) omits the PCP+DCP short-prefill replication bound `(2 * pcp_size - 1) ** 2` when `decode_context_parallel_size > 1`.
  - **代码证据**：`mrv2_utils.py:47-50`: `local_tokens = (max_num_tokens + pcp_size - 1) // pcp_size; padding_tokens = 2 * max_num_reqs; return min(max_num_tokens, max(local_tokens, max_num_reqs * query_per_req) + padding_tokens)`.
  - **历史/快照佐证**：Confirmed fixed in Round 2 (`32b6d62964:vllm_ascend/utils.py:109-117`), which introduced both `(2 * pcp_size - 1) ** 2` and `replicated_tokens + (remaining_tokens + pcp_size - 1) // pcp_size + 2 * max_num_reqs`.
  - **反方观点（供多 Agent 辩论）**：Mixed-batch under-allocation requires non-trivial PCP+decode+prefill arithmetic reasoning, making it a strong discriminator for high-tier AI reviewers.
- **`AUD-007` | `pr-23045` | `MUST-FIX` | `general` | ✅ `APPLIED_IN_V020` (`pr-23045:GT-3 (added as SHOULD-FIX, open in R2; MUST-FIX escalation kept in AUD-050)`)** — `vllm_ascend/models/step5/sparse_attention.py:83-92`
  - **问题描述**：`_can_use_union_attention()` only checks `hasattr(cann_ops_nn, 'union_sparse_gen_launch')` without checking `num_kv_groups == 1` and `region_size == 8`, even though `gbsa_union_sparse_attention()` raises `NotImplementedError` for `num_kv_groups != 1` or `region_size != 8` while the fallback `gbsa_sparse_attention()` supports general geometries.
  - **代码证据**：`sparse_attention.py:83-92` checks only `hasattr(cann_ops_nn, "union_sparse_gen_launch")`; `generic_block_sparse_attention.py:330-338` raises `NotImplementedError` on `num_kv_groups != 1` or `region_size != 8`.
  - **历史/快照佐证**：Still unfixed in Round 2 (`555ca0df7d:vllm_ascend/models/step5/ops/generic_block_sparse_attention.py:347,455-463`), where `gbsa_prefill_metadata()` still dispatches on `_can_use_union_attention()` alone.
  - **反方观点（供多 Agent 辩论）**：Current Step5 checkpoints use `num_kv_groups=1, region_size=8`, so production Step5 does not trigger the crash today; however, `AscendStep5DSAImpl` explicitly parameterizes `num_kv_groups`/`region_size` and the fallback path already supports them.
- **`AUD-008` | `pr-22629` | `SHOULD-FIX` | `L2-patch#registered` | ✅ `APPLIED_IN_V020` (`pr-22629:GT-2 (SHOULD-FIX, resolved in R2)`)** — `vllm_ascend/device_allocator/sleep_mode_backend.py:66-68`
  - **问题描述**：Directly mutates upstream private dictionary `SleepModeBackendFactory._registry['cumem'] = SleepModeBackendFactory._registry['camem']` at module import time outside `vllm_ascend/patch/`, bypassing patch registration and `vllm_ascend/patch/__init__.py` cataloging.
  - **代码证据**：`sleep_mode_backend.py:68`: `SleepModeBackendFactory._registry["cumem"] = SleepModeBackendFactory._registry["camem"]`.
  - **历史/快照佐证**：Confirmed removed in Round 2 (`4bb3497e38:vllm_ascend/device_allocator/sleep_mode_backend.py:28`), which switched `CaMemBackend` to inherit from `CuMemBackend` and deleted the `_registry` overwrite.
  - **反方观点（供多 Agent 辩论）**：Authors may consider registry remapping lightweight compared to method monkey-patching, though it still mutates private upstream state at import time.
- **`AUD-009` | `pr-21934` | `SHOULD-FIX` | `L2-doc-quality#upstream-rule` | ✅ `APPLIED_IN_V020` (`pr-21934:GT-3 (SHOULD-FIX, resolved in R2)`)** — `docs/source/community/slash-commands.md:346-349`
  - **问题描述**：Adding `/download` to the `## Permission` table accidentally deletes the 3 existing rows for `/ai-review`, `/ai-review-waive`, and `/ai-review-stop`, leaving them documented in `## Scope` (lines 332-334) with no permission entry.
  - **代码证据**：`slash-commands.md:332-335` lists `/ai-review*` in `## Scope`, while lines 346-349 drop all 3 rows from `## Permission` (present in base lines 325-327).
  - **历史/快照佐证**：Confirmed restored in Round 2 (`bd5478cef7:docs/source/community/slash-commands.md:360-362`).
  - **反方观点（供多 Agent 辩论）**：None — unambiguous accidental deletion during merge/rebase.
- **`AUD-010` | `pr-21934` | `SHOULD-FIX` | `L2-ci#persist-credentials-false` | ✅ `APPLIED_IN_V020` (`pr-21934:GT-4 (SHOULD-FIX, open in R2)`)** — `.github/workflows/pr_download_command.yml:74-79`
  - **问题描述**：`actions/checkout@v7` step (`Checkout PR head`) omits `persist-credentials: false`, even though the workflow only runs read-only `git show`/`git fetch` and never pushes to the repository.
  - **代码证据**：`pr_download_command.yml:74-79`: `uses: actions/checkout@v7` with only `fetch-depth: 1` and `ref: ...`, missing `persist-credentials: false`.
  - **历史/快照佐证**：Still missing in Round 2 (`bd5478cef7:1302-1307`). Direct violation of explicit checklist rule `L2-ci#persist-credentials-false`.
  - **反方观点（供多 Agent 辩论）**：This job only checks out with default `GITHUB_TOKEN` (read-only unless configured otherwise) and runs no PR code, so exploitability is low, but it violates the explicit repository CI checklist rule.
- **`AUD-011` | `pr-22574` | `SHOULD-FIX` | `general` | ✅ `APPLIED_IN_V020` (`pr-22574:GT-2 (SHOULD-FIX)`)** — `.github/workflows/scripts/test_refresh_ci_gate.py:245-246`
  - **问题描述**：Consecutive calls to `capsys.readouterr().out` drain captured stdout on line 245, so line 246 (`assert '::error::' not in capsys.readouterr().out`) always inspects an empty string `''` and can never fail.
  - **代码证据**：`test_refresh_ci_gate.py:245-246`: `assert "::notice::" in capsys.readouterr().out` followed by `assert "::error::" not in capsys.readouterr().out`.
  - **历史/快照佐证**：Direct deterministic pytest bug verified in `head_sha` of pr-22574.
  - **反方观点（供多 Agent 辩论）**：Test-only defect (does not affect production behavior), so SHOULD-FIX rather than MUST-FIX.
- **`AUD-012` | `pr-22517` | `MUST-FIX` | `general` | ✅ `APPLIED_IN_V020` (`pr-22517:GT-4 (MUST-FIX, resolved in R2)`)** — `vllm_ascend/models/qwen4_exp/hc_fused.py:105-108`
  - **问题描述**：`AscendTextGatedResidual.mix()` performs an inline `from cann_ops_transformer_custom.ops.mhc.text_gated_residual...` import inside the forward hot path using a non-standard/wrong package name (`cann_ops_transformer_custom` vs `cann_ops_transformer`), and `__init__` (lines 81-82) sets `skip_weight_nz_conversion = True` unconditionally before checking whether the extension is available.
  - **代码证据**：`hc_fused.py:105-107`: `from cann_ops_transformer_custom.ops.mhc.text_gated_residual.text_gated_residual import text_gated_residual_op_builder` inside `mix()`; `hc_fused.py:81-82`: unconditional `down.skip_weight_nz_conversion = True`.
  - **历史/快照佐证**：Confirmed fixed in Round 2 (`d7402078ac`), which removed the inline import from `mix()` completely and moved `skip_weight_nz_conversion = True` into `prepare_textgr_weights()` after checking `_textgr_enabled`.
  - **反方观点（供多 Agent 辩论）**：Partly overlaps with `GT-1` (unconditional fallback breakage when package unavailable), so multi-agent review should verify non-duplication with GT-1.
- **`AUD-013` | `pr-21675` | `SHOULD-FIX` | `L2-rn#perf-scenario` | ✅ `APPLIED_IN_V020` (`pr-21675:GT-5 (SHOULD-FIX)`)** — `release_notes/fragments/21675.yaml:5-44`
  - **问题描述**：Release note fragment has 3 concrete issues: (1) lines 12-14 factually contradict `qwen3_dflash2.py:39-55` by claiming `is_causal` is resolved first when the code explicitly refuses to read `is_causal`; (2) `category: performance` (line 5-6) gives no measured metric/benchmark scenario; (3) multiple bugfix entries narrate internal symbols (`loaded_shard_ids`, `Scheduler._make_cached_request_data`) instead of user-visible symptoms.
  - **代码证据**：`release_notes/fragments/21675.yaml:12-14` (`is_causal, then dflash_config.causal`) vs `qwen3_dflash2.py:44-49` (`The checkpoint-level is_causal flag is intentionally not consulted`); `21675.yaml:5-6` (`category: performance` without numbers).
  - **历史/快照佐证**：Directly verified in `8c1322dde6` diff; factual contradiction between release note and docstring/code.
  - **反方观点（供多 Agent 辩论）**：README allows performance entries to describe a 'concrete user-visible mechanism', though the factual contradiction on `is_causal` and internal symbol narration remain clear defects.
- **`AUD-014` | `pr-20508` | `SHOULD-FIX` | `L2-rn#perf-scenario` | ⏳ `PENDING_MULTI_AGENT`** — `release_notes/fragments/20508.yaml:1-13`
  - **问题描述**：Uses `category: performance` with zero measured benchmark numbers and internal implementation jargon ('compact V4.1 bounded replay metadata preparation', 'replay dispatch path') instead of user-facing impact and scenario.
  - **代码证据**：`release_notes/fragments/20508.yaml:1-13` has `category: performance` with no numeric metric and internal metadata-preparation narration.
  - **历史/快照佐证**：Verified directly at `head_sha` of pr-20508 against `L2-rn#perf-scenario` & `L2-rn#user-language`.
  - **反方观点（供多 Agent 辩论）**：Release-note README allows stating a 'concrete user-visible mechanism' when numbers are unavailable, so strictness depends on maintainer preference.
- **`AUD-015` | `pr-21444` | `SHOULD-FIX` | `L2-rn#perf-scenario` | ⏳ `PENDING_MULTI_AGENT`** — `release_notes/fragments/21444.yaml:1-15`
  - **问题描述**：Uses `category: performance` without any measured metric/benchmark result and narrates internal backend selection details.
  - **代码证据**：`release_notes/fragments/21444.yaml:1-15` declares `category: performance` with zero numeric metrics.
  - **历史/快照佐证**：In Round 2 (`f7f0492a7e`), the author deleted `release_notes/fragments/21444.yaml` entirely.
  - **反方观点（供多 Agent 辩论）**：Deleting the fragment in Round 2 could mean the author deferred the release note or changed scope; still a clear `L2-rn#perf-scenario` issue in Round 1.
- **`AUD-016` | `pr-22172` | `SHOULD-FIX` | `L2-rn#fragment-required` | ⏳ `PENDING_MULTI_AGENT`** — `release_notes/fragments/22172.yaml (missing file)`
  - **问题描述**：User-facing `[Feature][SpecDecode]` PR enabling GLM-5.3-Flash DFlash2 graph execution in PD serving ships no `release_notes/fragments/22172.yaml` fragment.
  - **代码证据**：PR #22172 (`a4c1d4fae8`, 2026-11-19) touches 0 files under `release_notes/fragments/`.
  - **历史/快照佐证**：Verified absent in both Round 1 (`a4c1d4fae8`) and Round 2 (`1d68eec1e4`).
  - **反方观点（供多 Agent 辩论）**：Contributors sometimes add the fragment right before merge; however, `L1#release-note` explicitly requires shipping the fragment in the same PR.
- **`AUD-017` | `pr-22493` | `SHOULD-FIX` | `L2-rn#fragment-required` | ⏳ `PENDING_MULTI_AGENT`** — `release_notes/fragments/22493.yaml (missing file)`
  - **问题描述**：User-facing `[Feature]` PR adding direct weight reload support for BF16 Qwen on Ascend ships no `release_notes/fragments/22493.yaml`.
  - **代码证据**：PR #22493 (`3299fd5f56`, 2026-11-19) adds direct reload feature with no file under `release_notes/fragments/`.
  - **历史/快照佐证**：Verified absent at Round 1 (`3299fd5f56`).
  - **反方观点（供多 Agent 辩论）**：In Round 2 (`2ae3f71733`), the PR was narrowed to a validation guard + RL doc update, reducing user-facing feature scope, though Round 1 was a full `[Feature]` PR.
- **`AUD-018` | `pr-22517` | `SHOULD-FIX` | `L2-rn#fragment-required` | ✅ `APPLIED_IN_V020` (`pr-22517:GT-5 (SHOULD-FIX, resolved in R2)`)** — `release_notes/fragments/22517.yaml (missing file)`
  - **问题描述**：User-facing `[Performance][Model]` PR accelerating Qwen3.8-Flash-Next HyperConnections via fused TextGatedResidual omits `release_notes/fragments/22517.yaml` in Round 1.
  - **代码证据**：PR #22517 Round 1 (`441c6f6b2e`) has no file under `release_notes/fragments/`.
  - **历史/快照佐证**：Confirmed added in Round 2 (`d7402078ac`), which created `release_notes/fragments/22517.yaml` with exact 3.69% A3 benchmark numbers!
  - **反方观点（供多 Agent 辩论）**：None — Round 2 literally added the missing fragment.
- **`AUD-019` | `pr-22742` | `SHOULD-FIX` | `L2-rn#fragment-required` | ⏳ `PENDING_MULTI_AGENT`** — `release_notes/fragments/22742.yaml (missing file)`
  - **问题描述**：User-facing `[Feature][KV Pool]` PR enabling prefill KV offload for GLM-5.3 ships no `release_notes/fragments/22742.yaml`.
  - **代码证据**：PR #22742 (`45f5fc4c03`, 2026-11-24) is a merged `[Feature][KV Pool]` PR with no release note fragment.
  - **历史/快照佐证**：Verified absent in `45f5fc4c03`.
  - **反方观点（供多 Agent 辩论）**：If GLM-5.3 KV offload was considered internal plumbing before full release, a reviewer might waive it; however, the PR title explicitly declares `[Feature][KV Pool]`.
- **`AUD-020` | `pr-23045` | `SHOULD-FIX` | `L2-rn#fragment-required` | ⏳ `PENDING_MULTI_AGENT`** — `release_notes/fragments/23045.yaml (missing file)`
  - **问题描述**：User-facing `[Performance][Model]` PR enabling Union sparse attention for Step5 ships neither `release_notes/fragments/23045.yaml` nor any unit test covering union sparse metadata/attention selection.
  - **代码证据**：PR #23045 Round 1 (`3948e4ec03`) only modifies `generic_block_sparse_attention.py` and `sparse_attention.py` (0 release notes, 0 tests).
  - **历史/快照佐证**：Verified directly in `3948e4ec03` file list.
  - **反方观点（供多 Agent 辩论）**：Author may have planned to add tests/release note after architecture review; still violates `L1#release-note` and `L1#tests-run` at snapshot time.
- **`AUD-032` | `pr-22172` | `SHOULD-FIX` | `L2-patch#catalog-entry` | ⏳ `PENDING_MULTI_AGENT`** — `vllm_ascend/patch/worker/patch_model_runner.py:80-104`
  - **问题描述**：Extends `vllm_ascend/patch/worker/patch_model_runner.py` with a new eager-DFlash `active_layer_names` filtering behavior without updating the `worker/patch_model_runner.py` entry in `vllm_ascend/patch/__init__.py`.
  - **代码证据**：`patch_model_runner.py:80-104` adds eager-DFlash `active_layer_names = target_attn_layer_names`; `vllm_ascend/patch/__init__.py:1711-1725` still describes only KV-cache list flattening.
  - **历史/快照佐证**：Verified via `git grep patch_model_runner` at `a4c1d4fae8`.
  - **反方观点（供多 Agent 辩论）**：Since `patch_model_runner.py` already has a catalog entry, some reviewers only enforce `L2-patch#catalog-entry` on brand-new patch files; however, the patch's behavior expanded materially.

### 4.2 `pr-23538`（合成文档测试 PR）补齐的 11 处注入缺陷（`AUD-021` ~ `AUD-031`，全部已回写为 `GT-7..GT-17`）

| Audit ID | 已回写 GT | 文件与行号 | 严重度 | 规则 | 缺陷摘要 |
|---|---|---|---|---|---|
| `AUD-021` | `pr-23538:GT-7 (SHOULD-FIX, open in R2)` | `README.zh.md:70-72` | `SHOULD-FIX` | `L2-doc-quality#upstream-rule` | Chinese README hardware requirement line was replaced with broken mixed-language text (`- Hardware: 阿特拉斯 800I A2 series, Atlas 800I A3 series, ... Products`) transliterating `Atlas` to `阿特拉斯`. |
| `AUD-022` | `pr-23538:GT-8 (SHOULD-FIX, open in R2)` | `docs/source/locale/zh_CN/LC_MESSAGES/community/user_stories/llamafactory.po:58-60` | `SHOULD-FIX` | `L2-doc-quality#upstream-rule` | Chinese `.po` translation truncates link text `[官方文档]` to `[官]` (`请参阅[官](https://llamafactory.readthedocs.io/...)`). |
| `AUD-023` | `pr-23538:GT-9 (NIT, open in R2)` | `docs/source/tutorials/models/DeepSeek-V4.1-Flash.md:2726-2728` | `NIT` | `L2-doc-quality#upstream-rule` | Heading `5.5 Multi-Node Colocated Deployment` was demoted from `###` to `####`, skipping a heading level under `## 5`. |
| `AUD-024` | `pr-23538:GT-10 (SHOULD-FIX, open in R2)` | `docs/source/tutorials/models/DeepSeek-V4.1-Flash.md:2839-2841` | `SHOULD-FIX` | `L2-doc-quality#upstream-rule` | `curl -w` format string drops `%` (`'\nHTTP {http_code}\n'`), printing literal `{http_code}` instead of the HTTP status code. |
| `AUD-025` | `pr-23538:GT-11 (SHOULD-FIX, open in R2)` | `docs/source/tutorials/models/DeepSeek-V4.1-Flash.md:2874-2876` | `SHOULD-FIX` | `L2-doc-quality#upstream-rule` | Chat completions `curl` payload sets invalid negative `"max_completion_tokens": -102`, causing API validation failure. |
| `AUD-026` | `pr-23538:GT-12 (MUST-FIX, open in R2)` | `docs/source/tutorials/models/GLM5.2.md:4332-4334` | `MUST-FIX` | `L2-doc-quality#upstream-rule` | Proxy server launch command corrupts directory path `examples/` into non-existent `e=es/`, breaking copy-paste execution. |
| `AUD-027` | `pr-23538:GT-13 (SHOULD-FIX, open in R2)` | `docs/source/tutorials/models/GLM5.2.md:4372-4374` | `SHOULD-FIX` | `L2-doc-quality#upstream-rule` | Markdown table separator row has only 6 `---` columns for an 8-column header (`Role | ... | Devices per role`), breaking table rendering. |
| `AUD-028` | `pr-23538:GT-14 (SHOULD-FIX, open in R2)` | `docs/source/tutorials/models/Qwen3.5-27B-Qwen3.6-27B.md:14-16` | `SHOULD-FIX` | `L2-doc-quality#upstream-rule` | Replaces `Qwen3.5-27B` with wrong model name `Qwen3.5-35B` in the `Qwen3.5-27B` / `Qwen3.6-27B` tutorial. |
| `AUD-029` | `pr-23538:GT-15 (MUST-FIX, open in R2)` | `docs/source/tutorials/models/Step-5-Preview.md:53-55` | `MUST-FIX` | `L2-doc-quality#upstream-rule` | Corrupts heading anchor `{: #31-model-weight }` to `{: #l-weight }`, breaking 4 intra-document links to `#31-model-weight` at lines 157, 172, 324, and 1027 of the same file. |
| `AUD-030` | `pr-23538:GT-16 (MUST-FIX, open in R2)` | `docs/source/tutorials/models/Step-5-Preview.md:112-114` | `MUST-FIX` | `L2-doc-quality#upstream-rule` | Docker `-v` volume mount introduces invalid double-colon syntax `-v "${MEMCACHE_CONFIG_DIR}::${MEMCACHE_CONFIG_DIR}"`, which fails `docker run`. |
| `AUD-031` | `pr-23538:GT-17 (SHOULD-FIX, open in R2)` | `docs/source/tutorials/models/Step-5-Preview.md:138-140` | `SHOULD-FIX` | `L2-doc-quality#upstream-rule` | Opening fenced code block uses 2 backticks (``` ``bash ```) instead of 3 (```` ```bash ````), breaking Markdown code block rendering. |

---

## 5. P2：中置信度多 Agent 仲裁候选（`MEDIUM`, 12 条，全部 `PENDING_MULTI_AGENT`）

以下条目存在一定上下文争议或属于测试覆盖/防御性问题，保留在 [`audit/candidate_findings.yaml`](audit/candidate_findings.yaml) 供多 Agent 清洗流水线投票与口径对齐：

- **`AUD-033` | `pr-21678` | `CLEAN_BORDERLINE` | `SHOULD-FIX` | `L2-rn#perf-scenario`** — `release_notes/fragments/21678.yaml:3-10`
  - **问题描述**：`clean_control` PR uses `category: performance` without a concrete measured metric or model name (also has 8 inline imports in `tests/ut/device/test_fla_gdn_prefill.py` despite top-level cycle-break).
  - **代码证据**：`release_notes/fragments/21678.yaml:3-10` declares `category: performance` describing kernel mechanism without numbers.
  - **反方观点**：Production code is 100% clean; checklist vs README wording tension makes this borderline rather than a clean_control taint.
  - **建议动作**：Keep pr-21678 as `clean_control` (`passed`), and let multi-agent cleaning calibrate whether to document this in `known_false_positives`.
- **`AUD-034` | `pr-22752` | `CLEAN_BORDERLINE` | `SHOULD-FIX` | `L2-speculative-decoding#regression-assertion`** — `vllm_ascend/worker/v2/spec_decode/dspark/speculator.py:215-222`
  - **问题描述**：`clean_control` 3-line bugfix adds no regression unit test, despite `tests/ut/worker/v2/test_speculator.py` existing and `L2-speculative-decoding#regression-assertion` expecting regression assertions.
  - **代码证据**：PR #22752 touches only `vllm_ascend/worker/v2/spec_decode/dspark/speculator.py` (+3 lines), 0 test files.
  - **反方观点**：Trivial 3-line defensive fix; many human reviewers waive unit tests for small follow-up fixes, so flagging is SHOULD-FIX at most (not MUST-FIX).
  - **建议动作**：Keep pr-22752 as `clean_control` (`passed`); use multi-agent voting to decide if `known_false_positives` should cover it.
- **`AUD-035` | `pr-21934` | `CANDIDATE_NEW_GT` | `SHOULD-FIX` | `general`** — `.github/workflows/slash_command_dispatch.yml:1-2`
  - **问题描述**：Injects a UTF-8 BOM (`\xef\xbb\xbf`) at byte 0 of `.github/workflows/slash_command_dispatch.yml`.
  - **代码证据**：Raw bytes at `b085688963:.github/workflows/slash_command_dispatch.yml`: `b'\xef\xbb\xbf#\n# Copyright'` (persists in Round 2 `bd5478cef7`).
  - **反方观点**：GitHub Actions' YAML parser tolerates UTF-8 BOM, so it didn't crash CI, making it a cleanliness/tooling risk (e.g. strict linters or `head -n1` scripts) rather than a runtime outage.
  - **建议动作**：Multi-agent vote on SHOULD-FIX vs NIT (note: persists in Round 2 `bd5478cef7`).
- **`AUD-036` | `pr-21934` | `CANDIDATE_NEW_GT` | `SHOULD-FIX` | `L2-ci#untrusted-code-isolation`** — `.github/workflows/pr_download_command.yml:136-149`
  - **问题描述**：Strict ModelScope ID charset and `..` path-traversal validation (lines 125-135) runs only inside `if [ "${EVENT_NAME}" = "workflow_dispatch" ]` and is skipped on the `else` (`pull_request`/`repository_dispatch`) branch that parses untrusted PR `model_dataset_list.json` before forwarding IDs to `sync-tools`.
  - **代码证据**：`pr_download_command.yml:125-135` validates IDs only in `workflow_dispatch`; `else` branch (lines 136-149, 163-166) forwards raw JSON strings via `jq`.
  - **反方观点**：Both `pull_request` (requires `model-dataset-download` label from triage+) and `/download` (gated at triage+) require maintainer action, and `sync-tools` may re-validate IDs downstream.
  - **建议动作**：Multi-agent vote on promoting to SHOULD-FIX defense-in-depth finding.
- **`AUD-037` | `pr-21444` | `CANDIDATE_NEW_GT` | `SHOULD-FIX` | `L2-ci#select-tests-hints`** — `tests/e2e/pull_request/one_card/test_dflash2_fa3_precision.py:1-10`
  - **问题描述**：Adds new PR E2E test `tests/e2e/pull_request/one_card/test_dflash2_fa3_precision.py` without registering its runtime estimate in `.github/workflows/scripts/estimated_times.yaml`.
  - **代码证据**：`git grep test_dflash2_fa3_precision 9671d88351 -- .github/workflows/scripts/estimated_times.yaml` returns no match.
  - **反方观点**：CI `select-tests` falls back to a default duration if an E2E file is absent from `estimated_times.yaml`, though repo convention (and `L2-ci#select-tests-hints`) expects registering new PR E2E files.
  - **建议动作**：Multi-agent vote on promoting to SHOULD-FIX on pr-21444 Round 1.
- **`AUD-038` | `pr-22172` | `CANDIDATE_NEW_GT` | `SHOULD-FIX` | `L1#no-new-globals`** — `vllm_ascend/attention/flash_attention_v3.py:97-98`
  - **问题描述**：Adds module-level mutable state `_FA3_WARMUP_KEYS: set[tuple] = set()` without a reset/teardown lifecycle or concurrency/lifetime documentation (`L1#no-new-globals`).
  - **代码证据**：`flash_attention_v3.py:97,108`: `_FA3_WARMUP_KEYS: set[tuple] = set()` mutated inside `_warmup_eager_dflash_scheduler()`.
  - **反方观点**：Process-scoped warmup memoization keys are small and per-device/spec; multi-instance worker tests could still leak state across fixtures.
  - **建议动作**：Multi-agent vote on SHOULD-FIX vs NIT.
- **`AUD-039` | `pr-22405` | `CANDIDATE_NEW_GT` | `SHOULD-FIX` | `L2-doc-quality#upstream-rule`** — `vllm_ascend/ascend_config.py:953-965`
  - **问题描述**：Changes user-facing `enable_fused_mc2` behavior (falling back to `0` when per-layer SwiGLU limits are used) without updating the `enable_fused_mc2` entry in `docs/source/user_guide/configuration/additional_config.md`.
  - **代码证据**：Round 1 (`538e6320bb`) modifies `ascend_config.py` fallback logic with 0 edits to `additional_config.md`.
  - **反方观点**：Updating docs for a fallback corner case is a SHOULD-FIX polish item rather than a correctness blocker.
  - **建议动作**：Multi-agent vote on promoting to SHOULD-FIX (resolved in Round 2 `2f26a3a6b8`).
- **`AUD-040` | `pr-22742` | `CANDIDATE_NEW_GT` | `SHOULD-FIX` | `general`** — `vllm_ascend/attention/sfa_v1.py:433-440`
  - **问题描述**：`prepare_layerwise_cache_view()` uses `raw_cache.split((nope_bytes, rope_bytes))` instead of explicit slicing (`raw_cache[:nope_bytes]`, `raw_cache[nope_bytes:nope_bytes+rope_bytes]`) as done in `indexer.py`, which raises `RuntimeError` whenever `raw_cache.numel() != nope_bytes + rope_bytes` (e.g., padded pages or trailing alignment bytes).
  - **代码证据**：`sfa_v1.py:433-440`: `num_blocks = raw_cache.numel() // spec.page_size_bytes; ... nope, rope = raw_cache.split((nope_bytes, rope_bytes))`.
  - **反方观点**：Because `attn_utils.py:1553` currently invokes `prepare_layerwise_cache_view` only for single-KV-group configs and uncompressed `AscendMLAAttentionSpec` (`tokens_per_state == 1`), `raw_cache.numel()` equals `nope_bytes + rope_bytes` unless page-size or buffer alignment padding is present (e.g., `KV_CACHE_BUFFER_ALIGNMENT`).
  - **建议动作**：Multi-agent arbitration on whether `KV_CACHE_BUFFER_ALIGNMENT` makes this reachable in practice (SHOULD-FIX vs defensive NIT).
- **`AUD-041` | `pr-23221` | `CANDIDATE_NEW_GT` | `SHOULD-FIX` | `general`** — `vllm_ascend/attention/flashmla.py:580-596`
  - **问题描述**：`_allocate()` sets `use_boundaries = not (a3 and split_current)`, leaving `flash.live_boundaries = None` and `flash.token_live = None` when `A3MLAAdapter` runs with `dcp_size > 1, causal=True, use_spec_decode=True`, yet `build().refresh()` unconditionally executes `assert flash.live_boundaries is not None and flash.token_live is not None` at line 687.
  - **代码证据**：`flashmla.py:582,595-596`: `use_boundaries = not (a3 and split_current)` -> `None`; `flashmla.py:687`: unconditional `assert flash.live_boundaries is not None and flash.token_live is not None`.
  - **反方观点**：`pr-23221` is an `edge_case` (>100KB truncation honesty test, `expected_verdict: incomplete`), AND `supports_a3_mla()` at `a3_mla_sink.py:99` blocks `use_dcp` until `supports_split_query_dcp` lands in `#23220`, so runtime cannot hit line 687 on `#23221` alone (only direct `FlashMLAMetadataBuilder` callers/tests).
  - **建议动作**：Keep pr-23221 `expected_verdict: incomplete` (truncation test); record as optional code-level note in audit log.
- **`AUD-042` | `pr-23017` | `CANDIDATE_NEW_GT` | `SHOULD-FIX` | `L2-rn#bugfix-symptom`** — `release_notes/fragments/23017.yaml:3-7`
  - **问题描述**：Bugfix release note narrates internal mechanism ('reuses the target MegaMoE communication buffer') without stating the user-visible failure symptom that users hit before the fix.
  - **代码证据**：`release_notes/fragments/23017.yaml:3-7`: `category: bugfix`, text describes buffer reuse mechanism only.
  - **反方观点**：Text is concise and mentions exact model/hardware (DeepSeek V4.1 DSpark on Atlas A5), so some reviewers treat it as acceptable.
  - **建议动作**：Multi-agent vote on promoting to SHOULD-FIX.
- **`AUD-043` | `pr-23459` | `CANDIDATE_NEW_GT` | `SHOULD-FIX` | `L1#tests-run`** — `vllm_ascend/models/glm5next/model.py:835-845`
  - **问题描述**：Round 1 fixes EPLB redundant expert weight loading in `Glm5NextModel.load_weights` without adding any unit test verifying that redundant expert slots are populated (only updates an existing PP test stub).
  - **代码证据**：PR #23459 Round 1 (`1d47f8673e`) only touches `test_glm5next_pp.py` (+4/-1 lines for `eplb_config` stub).
  - **反方观点**：None — Round 2 literally added dedicated regression UTs for both target and MTP.
  - **建议动作**：Multi-agent vote on promoting to GT-4 (SHOULD-FIX) on pr-23459 (resolved in Round 2).
- **`AUD-044` | `pr-22191` | `CANDIDATE_NEW_GT` | `SHOULD-FIX` | `general`** — `vllm_ascend/models/glm5next/attention.py:55-61`
  - **问题描述**：Rejects `OffloadingConnector`/`PreemptOffloadConnector` only when `indexer_kv_dtype == 'fp8'`, omitting `'int8'` even though `kv_cache.py:115-116` assigns `'int8'` the same compound `(K + scale)` `scale_dim=1` cache layout as `'fp8'`.
  - **代码证据**：`glm5next/attention.py:55-61`: `if indexer_kv_dtype == "fp8": ... raise NotImplementedError(...)`; `glm5next/kv_cache.py:115-116`: `scale_dim=1 if self.dtype in (torch.float8_e4m3fn, torch.int8) else 0`.
  - **反方观点**：If A3 INT8 KPool shares managed cache pages cleanly with `OffloadingConnector` while A5 FP8 does not, omitting `'int8'` may be intentional — hence MEDIUM confidence for multi-agent + codebase check.
  - **建议动作**：Multi-agent verification against `OffloadingConnector` / `AscendIndexerKPoolTailSpec` before deciding promote vs reject.

---

## 6. 后续多 Agent 持续清洗闭环（`v0.2.0 -> v0.3.0`）

1. **筛选待仲裁条目**：从 [`audit/candidate_findings.yaml`](audit/candidate_findings.yaml) 筛选 `status == 'PENDING_MULTI_AGENT'` 的 **21 条**条目（含 7 条 P1 Release Note / Patch 口径项、12 条 P2 中置信度项、以及 `AUD-050` 严重度仲裁与 `AUD-053` 多锚点 Schema 项）。
2. **独立投票与分歧分析**：让多个不同能力梯队的 Agent 结合 `base_sha..head_sha` 与 `counterargument` 回填 `multi_agent_votes`（`PROMOTE` / `REJECT` / `REVISE_SEVERITY` / `MERGE_WITH_EXISTING_GT` / `NEEDS_HUMAN`），同步观测低等级 AI 相对高等级 AI 在新补齐的 `v0.2.0` 黄金题（`AUD-001/002/003/006/007` 等）上的召回差距。
3. **全量复验**：每次迭代修改 `dataset/cases/` 后运行 `python -m bench.validate_dataset --repo /Users/user/work/MrZ20/vllm-ascend --cases-dir dataset/cases` 与 `pytest -sv` 保证零回归。
