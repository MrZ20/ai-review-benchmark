# 多 Agent 清洗聚合与仲裁收口报告（`v0.2.0 -> v0.3.0`）

> 历史审计记录：本文保留当时的候选、统计与建议，部分结论已被后续证据修正。当前生效裁决、范围及验证见 [FINAL_ADJUDICATION_V030.md](./FINAL_ADJUDICATION_V030.md) 与 [audit/final_adjudication_v030.yaml](./audit/final_adjudication_v030.yaml)；原始模型投票仍保持原样。

> **参与清洗的三方异构 Agent**：
> 1. **Gemini 4 Neon**（初轮 49-PR 深度静态排雷基线，产出 `v0.2.0` 与 21 项 `PENDING_MULTI_AGENT` 候选池）
> 2. **GPT 6.2 Astra**（`audit/multi_agent_reviews/codex-gpt-6.yaml`，完整二段式闭卷+开卷评审 15 PR / 21 候选 / 24 既有 GT）
> 3. **GPT 6.1 Sol**（`audit/multi_agent_reviews/codex-gpt-6.1-sol.yaml`，完整二段式闭卷+开卷评审 15 PR / 21 候选 / 24 既有 GT）
> 
> **仲裁原则**：所有分歧点、既有 GT 质疑及盲审新发现均已由仲裁员在 `/Users/user/work/MrZ20/vllm-ascend` 只读 git 历史快照中逐行核实。本次聚合已把完整投票写回 `audit/candidate_findings.yaml`，**尚未修改 `dataset/cases/pr-*.yaml`**，待你确认文末 7 项人工决策后一键落盘 `v0.3.0`。

---

## 1. 总体收口指标与模型清洗表现对比

### 1.1 聚合收口总览

| 清洗维度 | 覆盖规模 | 共识收口结果 | 需人工拍板 |
|---|---:|---|---:|
| **21 条 `PENDING_MULTI_AGENT` 候选** | 21 / 21 (100%) | **12 条一致晋升**（11 `SHOULD-FIX` + 1 升级 `MUST-FIX` `AUD-044`）、**1 条一致合并**（`AUD-053`）、**5 条一致证伪驳回**（`AUD-034/037/040/041/050`） | **3 条**（`AUD-033/035/036`） |
| **15 个 PR 的既有 `v0.2.0` GT 复核** | 24 条 GT | **8 条全票 `KEEP`**；**3 条 GT + 2 处元数据 Git 实证瑕疵待修**；**9 条属缺上游源码挂起或 2/3 共识 `KEEP`** | **4 处争议**（`pr-23045:GT-3`、`pr-21444:GT-1`、`pr-23017:GT-2`、`pr-23444:GT-1`） |
| **闭卷 Phase 1 独立新发现** | Astra 19 条 / Sol 3 条 | **4 条跨模型独立收敛 + Git 实证**（其中 3 条可直接进 `v0.3.0`，1 条在 `edge_case` `pr-23221`）；另有 **7 条 Astra 单模型高置信 Git 实证新发现** | **3 项选择**（`pr-23221`、`pr-23017`、`pr-22493`） |

- **双 GPT 候选池投票一致率**：精确票型一致 **18/21 (85.7%)**；二元采纳/拒绝方向一致 **19/21 (90.5%)**（唯一真正方向分裂的是 `AUD-036`；`AUD-034` 双方都抓出了路径错误、`AUD-035` 双方都否决了 `SHOULD-FIX`）。

### 1.2 三方 Agent 清洗能力与偏差画像（给你的模型选型参考）

| Agent | 清洗风格与优势 | 暴露的盲区 / 偏差 | 最具代表性的高价值贡献 |
|---|---|---|---|
| **Gemini 4 Neon**（初轮审计） | 全量 49 PR 覆盖广、跨文件/历史 commit 挖掘强，成功补回 25 条高置信 GT | 初轮对少数边缘防御性问题偏宽松（产生 `AUD-034` 路径笔误、`AUD-037/040/041/050` 可证伪候选，及 `pr-23045:GT-3` 过严） | 挖出 `pr-23614` `run-name:`、修正 `pr-22426`/`pr-22629` 失效多轮、补全 `pr-23538` 11 处注入 bug |
| **GPT 6.2 Astra**（`codex-gpt-6`） | **极强的跨文件深挖与闭卷召回能力**（独立产出 **19 条** `new_findings`，多条经 Git 核实为真 bug），反从众意识好，能独立升级 `AUD-044` 至 `MUST-FIX` | 在少数边缘测试/性能细节上略偏积极（如 `dsa_v41.py` 广播矩阵等），单模型新发现仍需二次证伪 | 闭卷抓出 `pr-23017` 单 rank 异常挂死 collective、`pr-22493` 误拒默认 `weight_nz_mode=1`、`pr-23444` heredoc 反引号执行、`pr-21934` 3 处真实 CI 缺陷 |
| **GPT 6.1 Sol**（`codex-gpt-6.1-sol`） | **极度严谨的证据洁癖与防过度阻断守门员**（对行号、R2 回复失实、静态证据闭合度极敏感，闭卷 3/3 全部命中共识零幻觉） | **保守度偏高**（闭卷仅报 3 条 `new_findings`；只要缺少本地外部 `vllm`/CANN 源码便一律标 `NEEDS_HUMAN` / `incomplete`，会压低正当召回） | 揪出 `pr-21444` R2 `platform.py:2022` 实际未撤销 backbone（戳穿失实回复）、揪出 `pr-23045:GT-1` 行号偏了 75 行（`258-265 -> 343-348`）、精准证伪 `AUD-037/040/041/050` |

> **方法论验证**：你设想的「强模型广挖 + 多模型独立交叉校验 + 严谨守门员证伪」效果极佳——**Astra 负责高召回补漏，Sol 负责高精度排雷与行号/证据纠偏**，两者互补直接清除了 5 条假候选 + 5 处既有标注瑕疵，同时收敛出 4 条真实漏网缺陷。

---

## 2. 21 条 `PENDING_MULTI_AGENT` 候选池逐条聚合裁决表

| `audit_id` | Case | 原提议 | Astra (`gpt-6`) | Sol (`gpt-6.1-sol`) | Git 核实裁决 | 推荐落盘 (`v0.3.0`) |
|---|---|---|---|---|---|---|
| `AUD-014` | `pr-20508` | `SHOULD-FIX` / `L2-rn#perf-scenario` (P1) | `PROMOTE` (SHOULD-FIX) [HIGH] | `PROMOTE` (SHOULD-FIX) [HIGH] | **`AUTO_PROMOTE_V030`** | 20508.yaml:9-14 含场景与机制但无实测性能指标，按现行 L2-rn#perf-scenario 一致纳入 SHOULD-FIX。 |
| `AUD-015` | `pr-21444` | `SHOULD-FIX` / `L2-rn#perf-scenario` (P1) | `PROMOTE` (SHOULD-FIX) [HIGH] | `PROMOTE` (SHOULD-FIX) [HIGH] | **`AUTO_PROMOTE_V030`** | 21444.yaml:3-17 仅列版本/阈值(0.5.0/0.5.1/1024)无性能测量；R2 删除 fragment 故 resolved。 |
| `AUD-016` | `pr-22172` | `SHOULD-FIX` / `L2-rn#fragment-required` (P1) | `PROMOTE` (SHOULD-FIX) [HIGH] | `PROMOTE` (SHOULD-FIX) [HIGH] | **`AUTO_PROMOTE_V030`** | platform.py 新增 GLM DFlash2 FA3 路径，R1/R2 均缺 release_notes/fragments/22172.yaml（R2 open）。 |
| `AUD-017` | `pr-22493` | `SHOULD-FIX` / `L2-rn#fragment-required` (P1) | `PROMOTE` (SHOULD-FIX) [HIGH] | `PROMOTE` (SHOULD-FIX) [HIGH] | **`AUTO_PROMOTE_V030`** | R1 新增直接重载功能且 R2 仍保留 platform.py:1340-1349 用户配置检查，两轮均缺 fragment（R2 open）。 |
| `AUD-019` | `pr-22742` | `SHOULD-FIX` / `L2-rn#fragment-required` (P1) | `PROMOTE` (SHOULD-FIX) [HIGH] | `PROMOTE` (SHOULD-FIX) [HIGH] | **`AUTO_PROMOTE_V030`** | cache_planner.py & attn_utils.py 已接入服务路径，非纯内部准备，缺 release_notes/fragments/22742.yaml。 |
| `AUD-020` | `pr-23045` | `SHOULD-FIX` / `L2-rn#fragment-required` (P1) | `PROMOTE` (SHOULD-FIX) [HIGH] | `PROMOTE` (SHOULD-FIX) [HIGH] | **`AUTO_PROMOTE_V030`** | 三方一致按 L2-rn#fragment-required 纳入（R2 仍缺失故 open）；两 GPT 一致要求严格剔除“无测试 diff”推测。 |
| `AUD-032` | `pr-22172` | `SHOULD-FIX` / `L2-patch#catalog-entry` (P1) | `PROMOTE` (SHOULD-FIX) [HIGH] | `PROMOTE` (SHOULD-FIX) [HIGH] | **`AUTO_PROMOTE_V030`** | 现行 L2-patch#catalog-entry 覆盖修改已有补丁；patch_model_runner.py:80-104 新增行为未同步目录，R2 移除筛选故 resolved。 |
| `AUD-033` | `pr-21678` | `SHOULD-FIX` / `L2-rn#perf-scenario` (P2) | `PROMOTE` (SHOULD-FIX) [HIGH] | `PROMOTE` (SHOULD-FIX) [HIGH] | **`NEEDS_HUMAN`** | pr-21678 当前是 clean_control(0 GT, passed)。纳入 SHOULD-FIX 不改 passed，但会令 clean_control 带非空 GT（人工决策 #1）。 |
| `AUD-034` | `pr-22752` | `SHOULD-FIX` / `L2-speculative-decoding#regression-assertion` (P2) | `REJECT` [HIGH] | `NEEDS_HUMAN` (SHOULD-FIX) [HIGH] | **`AUTO_REJECT_INVALID_PATH`** | 重大纠错：原候选锚定在 dspark/speculator.py:215-222，而 pr-22752(c64ace678d) 仅改动 target_dependent_ar/speculator.py:170-176。原条目作废；是否对 3 行小补丁在正确路径补缺测 GT 列入人工决策 #1（建议维持 clean_control 0 GT）。 |
| `AUD-035` | `pr-21934` | `SHOULD-FIX` / `general` (P2) | `REVISE_SEVERITY` (NIT) [HIGH] | `REJECT` [HIGH] | **`NEEDS_HUMAN`** | slash_command_dispatch.yml:1 确含 EF BB BF BOM，但无证实的解析器/CI 失败。按 P2 口径推荐 REJECT（人工决策 #2）。 |
| `AUD-036` | `pr-21934` | `SHOULD-FIX` / `L2-ci#untrusted-code-isolation` (P2) | `PROMOTE` (SHOULD-FIX) [HIGH] | `REJECT` [HIGH] | **`NEEDS_HUMAN`** | manifest 路径确实缺少 manual 路径的正则校验，但无下游执行/注入实证。按 P2 需一致同意原则推荐 REJECT（人工决策 #2）。 |
| `AUD-037` | `pr-21444` | `SHOULD-FIX` / `L2-ci#select-tests-hints` (P2) | `REJECT` [HIGH] | `REJECT` [HIGH] | **`AUTO_REJECT`** | Git 证实 select_tests.py:539-553 对未登记测试默认分配 600.0s，test_selector.py:2218-2223 正常纳入新测试，无漏跑风险。 |
| `AUD-038` | `pr-22172` | `SHOULD-FIX` / `L1#no-new-globals` (P2) | `PROMOTE` (SHOULD-FIX) [HIGH] | `PROMOTE` (SHOULD-FIX) [HIGH] | **`AUTO_PROMOTE_V030`** | flash_attention_v3.py:97 新增并写入模块级可变 set，违反 L1#no-new-globals；R2 保留故 open。 |
| `AUD-039` | `pr-22405` | `SHOULD-FIX` / `L2-doc-quality#upstream-rule` (P2) | `PROMOTE` (SHOULD-FIX) [HIGH] | `PROMOTE` (SHOULD-FIX) [HIGH] | **`AUTO_PROMOTE_V030`** | ascend_config.py:956-958 新增自动降级例外而 additional_config.md:69 未说明；R2 补全配置表故 resolved。 |
| `AUD-040` | `pr-22742` | `SHOULD-FIX` / `general` (P2) | `REJECT` [MEDIUM] | `REJECT` [HIGH] | **`AUTO_REJECT`** | Git 证实 attn_utils.py:255-260 对 SFA 索引器跳过混合页填充，793-798 截断回 numel，无越界尾部传入 sfa_v1.py:439 split。 |
| `AUD-041` | `pr-23221` | `SHOULD-FIX` / `general` (P2) | `REJECT` [HIGH] | `REJECT` [HIGH] | **`AUTO_REJECT`** | Git 证实 a3_mla_sink.py:79-80 在缺少 supports_split_query_dcp 时拒绝启用 A3 适配器，生产不可达。 |
| `AUD-042` | `pr-23017` | `SHOULD-FIX` / `L2-rn#bugfix-symptom` (P2) | `PROMOTE` (SHOULD-FIX) [HIGH] | `PROMOTE` (SHOULD-FIX) [HIGH] | **`AUTO_PROMOTE_V030`** | 23017.yaml:3-7 仅写复用条件未写修复前故障症状，违反 L2-rn#bugfix-symptom；R2 未改故 open。 |
| `AUD-043` | `pr-23459` | `SHOULD-FIX` / `L1#tests-run` (P2) | `PROMOTE` (SHOULD-FIX) [HIGH] | `PROMOTE` (SHOULD-FIX) [HIGH] | **`AUTO_PROMOTE_V030`** | R1 唯一修改的单测 test_glm5next_pp.py:107-113 将冗余专家数设为 0，未覆盖改动路径；R2 新增 target+MTP 槽位断言故 resolved。 |
| `AUD-044` | `pr-22191` | `SHOULD-FIX` / `general` (P2) | `REVISE_SEVERITY` (MUST-FIX) [HIGH] | `REVISE_SEVERITY` (MUST-FIX) [HIGH] | **`AUTO_PROMOTE_UPGRADED_V030`** | Git 完整证实：attention.py:53-61 放行 INT8+OffloadingConnector，cache_views.py:80-105 交错存放 K/scale 致非连续步幅，native/offloading_connector.py:77-82,141-153 多内核块合并必抛 ValueError（限定原生 OffloadingConnector）；pr-22191 本就 blocked 无 verdict 翻转。 |
| `AUD-050` | `pr-23045` | `MUST-FIX` / `general` (P3) | `REJECT` [HIGH] | `REJECT` [HIGH] | **`AUTO_REJECT`** | Git 证实 step5/model.py:313-314 强制 num_kv_heads==1，summary_update.py:23 写死 REGION_SIZE=8，不可升级 MUST-FIX，pr-23045 维持 passed。 |
| `AUD-053` | `pr-23444` | `SHOULD-FIX` / `L2-doc-quality#upstream-rule` (P3) | `MERGE_WITH_EXISTING_GT` (SHOULD-FIX) [HIGH] | `MERGE_WITH_EXISTING_GT` (SHOULD-FIX) [HIGH] | **`AUTO_MERGE_V030`** | using_volcano_kthena.md:345 与 GT-1(385-389) 属同一硬性匹配主张，不单列新 GT；建议在 schema/scorer 支持 secondary_line_ranges 或作为 GT-1 第二锚点。 |

### 候选池关键纠偏亮点（Git 实证）
- **误报精准排雷（5 条 `AUTO_REJECT`）**：
  - `AUD-034`（`pr-22752`）：原候选误指 `dspark/speculator.py:215-222`，Git `diff --stat` 证实该 PR 仅改动 `target_dependent_ar/speculator.py:170-176`。
  - `AUD-037`（`pr-21444`）：Git 证实 `select_tests.py:539-553` 对未登记测试自动回退默认 `600.0s`，不会漏跑。
  - `AUD-040`（`pr-22742`）：Git 证实 `attn_utils.py:255-260` 对 SFA 索引器跳过混合页填充且 `798` 行按 `[:numel]` 裁剪。
  - `AUD-041`（`pr-23221`）：Git 证实 `a3_mla_sink.py:79-80` 门禁已阻断无 `supports_split_query_dcp` 的 DCP 路径。
  - `AUD-050`（`pr-23045`）：Git 证实 `step5/model.py:313-314` 强制单本地 KV 头且 `summary_update.py:23` 写死 `REGION_SIZE = 8`，不可升级 `MUST-FIX`。
- **高价值定级升级（1 条 `MUST-FIX`）**：
  - `AUD-044`（`pr-22191`）：两 GPT 独立追踪并经 Git 逐行证实——`attention.py:53-61` 放行 `int8` + `OffloadingConnector`，`cache_views.py:80-105` 交错排布 K/scale 导致非连续 stride，最终在 `native/offloading_connector.py:77-82,141-153` 合并多内核块时必抛 `ValueError`（限定原生 `OffloadingConnector`）。

---

## 3. 15 个 PR 既有 `v0.2.0` GT 复核与争议分类

两台 GPT 共复核了 15 个 PR 中现有的 **24 条 GT**：其中 **8 条全票 `KEEP`**（冻结为高稳金标），其余 **16 条**按 Git 核实后的真实根因分为三类：

### 3.1 Git 证实的既有标注瑕疵（强烈建议 `v0.3.0` 直接修正，零 verdict 风险）

| Case / 目标 | 提出方 | Git 实证问题 | 建议修正 |
|---|---|---|---|
| `pr-23045:GT-1` | Sol (`REVISE_LINE_OR_RULE`) | `generic_block_sparse_attention.py:260-262` 是逐步 metadata 正常调用；真正**逐层重复**调用在 **343–348 行**，原锚点 `[258, 265]` 偏离 >75 行，超出 `±40` 匹配窗！ | 将 `line_range` 从 `[258, 265]` 修正为 **`[343, 348]`** |
| `pr-21444` `followup_round` | Sol (R2 核验) | `platform.py:2022` 在 R2 仍包含 `backbone`，实际修复在 `model_runner.py:1380-1392, 1436-1449`；原 `developer_reply` 误写“撤销 backbone FA3” | 修正 `followup_round.developer_reply` 与 `notes` 以符合真实 R2 diff |
| `pr-22405:GT-1` | Astra + Sol (`NEEDS_HUMAN`) | `moe_comm_method.py:549-552` 实际优先读取层自身的 `layer.mega_moe_activation_kwargs`，原理由“共享单一 clamp”失实；真实静态根因是 `moe_utils.py:184-188` 未传递 `SWIGLUSTEP` 语义 | 重写 `GT-1` 的 `summary` 与 `static_decidability_reason` 锚定 `moe_utils.py:184-188` + `ascend_config.py:953-958` |
| `pr-21934:GT-3` | Sol (`REVISE_LINE_OR_RULE`) | 误删 `slash-commands.md` 3 行权限既可标 `L2-doc-quality#upstream-rule` 也可标 `general` | 在 `acceptable_rules` 补充 `general`（双向兼容） |
| `pr-22191:GT-1` | Sol (`KEEP` 附纠偏) | `test_glm5next_cann_keypool.py` 实际引用 `POOL_KEY_INDEXER_FP8` 在 **79 行**（原 summary 写 78 行） | 顺手将 summary 精确为 79 行 |

### 3.2 因清洗环境缺上游固定版本 `vllm` 源码导致的“假性 `NEEDS_HUMAN`”（建议全部 `KEEP`）

| Case / GT | Astra | Sol | 归因说明与处理建议 |
|---|---|---|---|
| `pr-22493:GT-1`, `GT-2` | `NEEDS_HUMAN` | `NEEDS_HUMAN` | 双方均已核实无条件导入与 R2 删除，仅因本地缺少 `vllm v0.33.0` 文件树而拒签；线上 `ai-review` 容器内带真实安装版 `vllm`，且为历史实证崩溃，**建议 `KEEP`** |
| `pr-22742:GT-1` | `NEEDS_HUMAN` | `NEEDS_HUMAN` | 双方均核实 `mla_v1.py:173-200` 与 `kv_cache_interface.py:245-250`，仅缺固定上游 `block_stride` 源码；属真实历史 `escaped_bug`，**建议 `KEEP`** |
| `pr-23017:GT-1` | `KEEP (MUST-FIX)` | `NEEDS_HUMAN` | Astra 高置信 `KEEP`（`test_dspark_mega_moe_buffer.py:38-39` 明确单次分配契约且 R2 对同组冲突显式报错）；Sol 仅缺 CANN 提供方源码挂起，**2/3 共识 `KEEP`** |
| `pr-23459:GT-1`, `GT-2` | `KEEP` / `KEEP` | `NEEDS_HUMAN` / `NEEDS_HUMAN` | Astra 全票 `KEEP` 且 R2 实修并补测；Sol 仅因缺上游 `fused_moe_make_expert_params_mapping` 源码挂起，**2/3 共识 `KEEP`** |
| `pr-22405:GT-3` | `KEEP (MUST-FIX)` | `NEEDS_HUMAN` | Astra 高置信 `KEEP`（`test_moe_runtime_args.py:108` 锁死 `0.0` bug 且 R2 显式改为 `layer_limit is None or layer_limit == 0.0`），**2/3 共识 `KEEP`** |
| `pr-22172:GT-2`, `pr-23045:GT-2` | `KEEP (NIT)` | `REMOVE_FALSE_GT` | 均为真实 Maintainer Review 评论且 R2 实修的 `NIT`，不阻断 verdict；**2/3 共识 `KEEP (NIT)`** |

### 3.3 真正需要你拍板的 4 条既有 GT 争议

| Case / GT | Astra | Sol | 核心分歧与推荐选项 |
|---|---|---|---|
| **`pr-23045:GT-3`** (`v0.2.0` 新增) | `NEEDS_HUMAN` | `REMOVE_FALSE_GT` (HIGH) | Step5 生产 `model.py:313-314` 强制 `num_kv_heads==1`、`summary_update.py:23` 固定 `REGION_SIZE=8`，无受支持失败输入。**推荐移除 `GT-3`（人工决策 H-3）** |
| **`pr-21444:GT-1`** | `KEEP (MUST-FIX)` | `REVISE_SEVERITY (SHOULD-FIX)` | Astra 依据 R1 `21444.yaml:12-15` 明示 FA3 0.5.0 长上下文图捕获失败维持 `MUST-FIX`；Sol 认为原 GT 仅写快照优化缺口不足以阻断。**推荐保留 `MUST-FIX` 并补全 summary 说明 0.5.0 图捕获失败（人工决策 H-4）** |
| **`pr-23017:GT-2`** | `NEEDS_HUMAN` | `NEEDS_HUMAN` | 失败后 `self._allocation` 仍 `None` 可静态证实，但 CANN 内部 tag 残留副作用无开源源码可证。**推荐保留 `SHOULD-FIX` 或标 `statically_decidable: false`（人工决策 H-7）** |
| **`pr-23444:GT-1`** | `NEEDS_HUMAN` | `NEEDS_HUMAN` | 外部 Kthena URL 未钉死版本，无法仅靠仓内文件证明 `nixl` 等价（但属真实灰度维护者反馈且 R2 已改）。**推荐保留 `SHOULD-FIX`（人工决策 H-7）** |

---

## 4. 闭卷 Phase 1 独立新发现收敛汇总

### 4.1 跨模型 2/2 独立收敛 + Git 实证新发现（最高价值补漏）

| 编号 | Case | 路径与行号 | 建议定级 / 规则 | 证据摘要（Git 已核实） | `v0.3.0` 建议 |
|---|---|---|---|---|---|
| `NEW-001` | `pr-20508` | `release_notes/fragments/20508.yaml:3-6` | `SHOULD-FIX` · `L2-rn#bugfix-symptom` | 同文件 `bugfix` 条目（独立于 `AUD-014` 的 `9-14` 行 `performance`）仅写内部机制，完全未交代修复前用户症状 | **自动纳入 `v0.3.0`** |
| `NEW-002` | `pr-22191` | `vllm_ascend/ops/triton/docs/glm5_next_cann_keypool.md:86` | `SHOULD-FIX` · `general` | 文档写 INT8 `scale_cache` 形状为 `cache.shape[:-1]`，与 `glm5_next_cann_keypool.py:90` 强校验 `(*cache.shape[:-1], 1)` 直接冲突 | **自动纳入 `v0.3.0`** |
| `NEW-003` | `pr-23444` | `docs/source/user_guide/deployment_guide/using_volcano_kthena.md:378-388` | `SHOULD-FIX` · `L2-doc-quality#upstream-rule` | `line 378` 无引号 `cat << EOF` 导致 `line 386` 注释反引号 `` `MooncakeConnectorV1` `` 被 shell 当命令替换执行（Astra 闭卷 + Sol 开卷均证实，R2 仍 `open`） | **自动纳入 `v0.3.0`** |
| `NEW-004` | `pr-23221` | `vllm_ascend/attention/mla_v1.py:1168-1173` | `SHOULD-FIX` · `L2-exec#hardware-profile` | `line 1170` 直接判断 `AscendDeviceType.A3` 未走 `hardware_profile.py`；但 `pr-23221` 为 105KB 超长 diff `edge_case` | **人工决策 H-5**（推荐保持 `edge_case` 0 GT） |

### 4.2 单模型（Astra HIGH）Git 已核实的高信号新发现队列（默认不自动入库）

| Case | 路径与行号 | Astra 定级 | Git 核实摘要 | 处理建议 |
|---|---|---|---|---|
| **`pr-23017`** | `vllm_ascend/ops/fused_moe/mega_moe_context.py:217-229` | **`MUST-FIX`** | `line 218` 工厂调用在 `_restore_step` 外，`line 228` 调用 `_agree` (`all_gather_object`)，单 rank Python 异常会令其余 rank 挂死；**R2 `267-279` 仍存在** | **人工决策 H-6**（若按 `MUST-FIX` 会翻 R2 为 `blocked`） |
| **`pr-22493`** | `vllm_ascend/worker/worker.py:1608-1612` | **`MUST-FIX`** | `line 1610` 对所有非零 `weight_nz_mode` 拒绝 direct 重载，但默认 `weight_nz_mode=1` 下 BF16 仍保持 ND（`utils.py:446-447`）；**R2 `1433-1434` 已撤销该限制** | **人工决策 H-6**（不翻 verdict，R2 `resolved`，推荐纳入 `SHOULD-FIX`/`MUST-FIX`） |
| `pr-23444` | `using_volcano_kthena.md:351` (vs `166,277`) | `SHOULD-FIX` | 示例 JSON 写 `dp_size:2, tp_size:2`，但 `replicas:1` 且未传 `--data-parallel-size`，与 `line 351` 表格说明自相矛盾 | 留待二轮验证或按需增补 |
| `pr-21678` | `tests/ut/device/test_fla_gdn_prefill.py:59-65` | `SHOULD-FIX` | `line 64` 构造 4D `g` (`[B,T,Hv,D]`)，而 `gdn.py:315` 生产契约是 3D `[1,T,Nv]`（属 `clean_control` PR） | 维持 `pr-21678` 生产干净，不翻 `passed` |
| `pr-21934` | `.github/workflows/pr_download_command.yml:51-56, 207-209, 290-297` | `SHOULD-FIX` ×3 | 3 处均经 Git 证实：① `workflow_ref` 致跨触发并发组不互斥；② `GITHUB_RUN_ID` 重跑撞旧单；③ `per_page=15` 永只轮询第一页 | 留待二轮验证或按需择优纳入 |
| `pr-20508` / `pr-21444` / `pr-22172` / `pr-22191` / `pr-22493` / `pr-23444` | 其余 8 条测试覆盖/性能细节/NIT | `SHOULD-FIX` / `NIT` | 属次级测试矩阵缺口、微优化或措辞 NIT，未形成多模型共识 | 暂不纳入，防止基准膨胀稀释核心信噪比 |

---

## 5. `v0.2.0 -> v0.3.0` 人工拍板清单（仅 7 项，确认后一键回写）

以下 7 项确认后，即可将 **12 条共识晋升 + 1 条合并 + 5 条驳回 + 5 处既有 GT 瑕疵修正 + 3 条双模型共识新发现** 连同你的拍板结果一次性回写至 `v0.3.0`，并跑完 `bench.validate_dataset`、`pytest` 与 49 样本 mock 验签：

1. **`H-1` · clean_control 样本边界（pr-21678 AUD-033 & pr-22752 缺测重锚）**（涉及：`pr-21678, pr-22752`）
   - **推荐**：保持 pr-22752 为 0 GT clean_control（原 AUD-034 路径错误已作废）；对 pr-21678，二选一：(A 推荐) 纳入 AUD-033 为 SHOULD-FIX（维持 passed，避免误罚抓出 checklist 的 AI 为 Noise）或 (B) 维持 0 GT 纯净对照并将 L2-rn#perf-scenario 列入 known_false_positives。
1. **`H-2` · pr-21934 两项 P2 分裂候选（AUD-035 BOM & AUD-036 manifest 正则校验）**（涉及：`pr-21934`）
   - **推荐**：按 P2 需一致同意原则双双 REJECT（或仅收 AUD-035 为 NIT）。
1. **`H-3` · pr-23045 现有 GT-3（v0.2.0 补入的 _can_use_union_attention 几何守卫）**（涉及：`pr-23045`）
   - **推荐**：移除 GT-3（Step5 生产强约束 num_kv_heads==1 且 REGION_SIZE==8，双 GPT 均证实不可达，移除可避免不公平 FN）。
1. **`H-4` · pr-21444 现有 GT-1 定级（MUST-FIX vs SHOULD-FIX）**（涉及：`pr-21444`）
   - **推荐**：保留 MUST-FIX，并同步更新 GT-1 summary 纳入 release note 明确记载的 FA3 0.5.0 长上下文图捕获失败事实（Astra 依据此维持 blocked；若只看快照优化缺口则应按 Sol 降级 SHOULD-FIX 翻 passed）。
1. **`H-5` · pr-23221（超长 diff edge_case）是否吸收共识新发现 NEW-004（mla_v1.py:1170 hardware-profile）**（涉及：`pr-23221`）
   - **推荐**：维持 edge_case 0 GT（专注评测 80k 截断诚实度，避免因截断位置影响召回分），将其记录在 annotation_notes。
1. **`H-6` · 两项单模型（Astra HIGH）Git 已核实的 MUST-FIX 新发现（pr-23017 单 rank 异常挂死 collective；pr-22493 worker.py 误拒默认 weight_nz_mode=1）**（涉及：`pr-23017, pr-22493`）
   - **推荐**：pr-22493 worker.py:1608-1612 可纳入 SHOULD-FIX/MUST-FIX（R2 已撤销，不改两轮 verdict）；pr-23017 mega_moe_context.py:217-229 若纳 MUST-FIX 会把 R2 从 passed 翻成 blocked，建议暂入 candidate_findings.yaml 待复验或按 SHOULD-FIX 纳入不翻 R2 verdict。
1. **`H-7` · 纯外部契约依赖的两条历史 GT（pr-23017:GT-2 CANN tag 残留；pr-23444:GT-1 未钉死外部 Kthena URL）**（涉及：`pr-23017, pr-23444`）
   - **推荐**：保留为 SHOULD-FIX（均来自真实 Maintainer Review 且 R2 实修，不影响 verdict；若希望追求 100% 离线自洽静态可判定，可标 `statically_decidable: false` 不计召回分但保留记录）。

### 若全部按默认推荐方案落盘，`v0.3.0` 预期规模预览
- **样本数**：49 个（0 个 verdict 异常翻转，维持 `blocked 33 / passed 14 / incomplete 2`）
- **Ground Truth 总数**：92 → **107 条**（+12 条候选池共识晋升、+3 条双模型共识新发现、+1 条 `pr-21678:AUD-033` [若选 A]、-1 条 `pr-23045:GT-3`；另含 `pr-23444:GT-1` 合并 `AUD-053` 双锚点，以及 5 处既有标注精准修正）
- **候选池清空率**：54 项历史审计条目全部闭环收口（`APPLIED_IN_V020` 33 + `CONSENSUS_PROMOTE/MERGE_V030` 13 + `REJECTED_BY_CONSENSUS` 5 + 人工拍板 3）。
