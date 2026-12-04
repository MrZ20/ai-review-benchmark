# v0.3.0 最终裁决、清洗与基准评估

审查日期：2026-12-03。起始仓库：`MrZ20/ai-review-benchmark`，基线 commit `dd511e49a741354e8d7e03115a18a262e8a2a530`。

用户已授权由助手完成原 H-1～H-7 的人工决策部分。本报告记录实际执行的裁决，不再保留待用户确认项。结论依据固定历史源码、原始评审记录、适用规则和可复现的 CPU 探针；模型多数票不直接充当 GT。

## 1. 结果与适用定位

**数据、评分工具与运行契约均已升级至 v0.3.0。** 49 个不同 PR 保留 114 条标注，其中 112 条参与静态缺陷评分；23 条新增、1 条撤回，净增 22 条。原两份评审 YAML 未修改，54 项历史审计条目及 19/3 条新发现均有可追溯的发布处置。

这个 benchmark 的优势是能回放真实 PR、追踪跨文件契约，并用 R2 区分“发现问题”和“验证修复”。完成本轮修正后，它适合作为规则、提示和评审引擎的开发回归集。它仍不足以单独支持模型能力排名或生产全量准入：数据公开且已参与规则调整，样本定向选择，纯净对照较少，部分外部规则尚需按固定版本准备。

| 维度 | v0.2.0 基线 | v0.3.0 |
|---|---:|---:|
| PR 数 | 49 | 49 |
| 保留 GT | 92 | 114 |
| 静态计分 GT | 未充分隔离外部证据 | 112；另保留 2 条历史非静态记录 |
| MUST / SHOULD / NIT | 49 / 37 / 6 | 51 / 57 / 6 |
| 纯净 / 非阻断对照 | 10 / 0 | 9 / 1 |
| full / protocol-only | 长 diff 空 GT 混入评分 | 47 / 2 |
| R2 样本 | 26 | 26；88 条静态更新 |
| R1 blocked / passed / incomplete | 33 / 14 / 2 | 33 / 14 / 2 |
| R2 blocked / passed | 4 / 22 | 5 / 21 |

统计来自实际 case YAML，由 [dataset/manifest.yaml](./dataset/manifest.yaml) 和 `bench.dataset_stats` 派生，未按预期的“约 107–108”反向调整标签。数据文件精确哈希、验证时间和命令见 [validation_v030.json](./audit/validation_v030.json)。

审查范围是：全 49 例的结构、commit、规则、锚点和 prompt 校验；对争议项、新候选及相关证据进行源码复核。**不声称重新独立证明了全部 114 条历史标注，也没有进行物理 NPU 故障复现。**

## 2. H-1～H-7 最终裁决

| 决策 | 已执行结果 | 理由及评分后果 |
|---|---|---|
| H-1 | `AUD-033` 纳入 SHOULD；`pr-21678` 改 `nonblocking_control`，保持 passed。`AUD-034` 撤回错误路径标注，`pr-22752` 保持 0 GT。 | 有非阻断规则问题就不应继续叫“纯净对照”；错误路径不证明真实测试覆盖疑问为假，不写 known-FP 豁免。另独立纳入 `pr-21678` 测试输入形状错误，仍为 SHOULD。 |
| H-2 | `AUD-035` 排除；`AUD-036` 暂缓。 | BOM 无实际失败证据；manifest 校验缺口的窄观察成立，但下游契约及有害结果未固定。不是按“P2 未全票就双双假阳性”处理。 |
| H-3 | 删除 `pr-23045:GT-3` 及 R2 期待，保留旧编号不用作新 GT。 | 多本地 KV head 被模型构造器拒绝；非 8 region 情况仍可从配置传入，但未建立受支持新失败路径。避免把不支持的输入当必修回归。 |
| H-4 | 原 `GT-1` 改 SHOULD、R2 resolved；独立新增 FA3 0.5.0 图捕获 `GT-3` MUST、R2 open。**R2 改 blocked。** | 两个不同根因必须分开；R2 保留 backbone 路由并修复 runner 优化条件，未移除默认 0.5.0 图路径风险。 |
| H-5 | `pr-23221`、`pr-24063` 均设 `protocol_only`。 | 大 diff 的空 GT 不能当“零缺陷”真值。发现不计 FP/FN；模型原始覆盖声明和执行器兜底分开测。 |
| H-6 | `pr-22493` 默认 BF16 mode-1 reload 误拒纳入 **MUST**，R2 resolved；`pr-23017` rank 异常 collective 仍暂缓，保留原提议 MUST。 | 前者有确定受支持路径；后者虽有函数级失配，上游初始化监督器会终止失败 worker 集合，尚不足以证明生产持续挂死。严重度不为保持 verdict 而下降。 |
| H-7 | 保留两条历史 SHOULD，但均设 `statically_decidable:false`。 | CANN 精确二进制契约和 Kthena mutable-main 契约没有固定为可供本次模型使用的静态证据。排除静态召回和 seeded R2；确认匹配时中性处理。 |

机器可读的最终执行记录：[audit/final_adjudication_v030.yaml](./audit/final_adjudication_v030.yaml)。`human_decisions_remaining: 0`。暂缓是有理由的发布裁决，不是把剩余决定重新交给用户。

### 2.1 H-4：不能把两个问题合成“保留 MUST，R2 已修”

原 `pr-21444:GT-1` 描述的是切换 FA3 后失去 FIA+GDN 条件下跳过 CPU snapshot/Event 等同步工作的机会。单凭这个性能退化不能证明阻断性故障。R2 通过 `model_runner.py` 的条件修正解决它，而 `platform.py` 仍保留 `backbone`。因此修正了原 `developer_reply`；新文案明确是回放用合成输入，不伪称作者原话。

独立问题是默认包版本与自动路由的矛盾：A2/A3 Docker 仍固定 FA3 0.5.0，自动选择目标模型 FA3；长全注意力、paged TND、KV 容量达到阈值的路径在原生算子中同步读取设备长度。R1 release note/测试已明确描述其图捕获限制；固定 tag 源码进一步确认这条分支不是“提供 scheduler metadata 就消失”。R2 未升级依赖或阻断该触发条件，故这条 MUST 仍 open。

证据包括 [R1 release note](https://github.com/vllm-project/vllm-ascend/blob/9671d8835185d95731d33b035fc5b07179af7565/release_notes/fragments/21444.yaml)、[R2 platform](https://github.com/vllm-project/vllm-ascend/blob/f7f0492a7e8768d8d93e916165eea0fe97728857/vllm_ascend/platform.py) 及 [FA3 v0.5.0 固定源码](https://github.com/MinghuasLab/flash-attention-npu/blob/2e5320494cb474365bacaf42c94abf0c7de0affc/csrc/ascend910/flash_attn_npu_3/flash_api.cpp#L459-L505)。逐段证据和范围在 [high_risk_v030.json](./audit/evidence/high_risk_v030.json)。这里依据源码与仓内文档裁定，不声称已在 NPU 上执行。

### 2.2 H-6：函数级 collective 失配不自动等于无人处理的生产挂死

`pr-23017` 的 factory 调用确在异常同步区之外。对原始函数 AST 做窄范围 CPU 替身探针，两轮均可得到：正常两个 rank 的 `_agree` 次数 `[4,4]`；rank 0 注入 Python 异常后为 `[3,4]`，另一个线程在模拟 barrier 超时。它证明本地控制流不对称。

继续追调用者后，证据改变了最终定级依据：生产调用来自 `load_draft_model` 的 worker 初始化；固定 vLLM v0.34.0 的 `MultiprocExecutor` 在初始化异常/EOF 后终止 worker 集合，包含 TERM/KILL 后备处理。这使“裸 helper 对端等待”不足以证明“真实 engine 长期不退出”。若后续找到不受监督终止的受支持调用路径，可按原提议 MUST 重新纳入；当前不降为 SHOULD 来维持分数，也不判成已证伪。

参考 [初次 factory 调用](https://github.com/vllm-project/vllm-ascend/blob/0a91e40c6a489368f14fa55d0e2a6ea73aa969be/vllm_ascend/ops/fused_moe/mega_moe_context.py#L217-L229)、[实际调用者](https://github.com/vllm-project/vllm-ascend/blob/0a91e40c6a489368f14fa55d0e2a6ea73aa969be/vllm_ascend/worker/v2/spec_decode/dspark/speculator.py#L95-L126)、[监督器 finally 清理](https://github.com/vllm-project/vllm/blob/62d4bc3c7e33b1b6c906e233e6af2d3506c482ca/vllm/v1/executor/multiproc_executor.py#L303-L312)。探针的范围和结果单独保存在 [audit/evidence](./audit/evidence/)。

`pr-22493` 则不同：配置控制的标准硬件在默认 `weight_nz_mode=1` 时使 BF16 保持 ND，R1 reload guard 却拒绝全部非零 mode，阻断文档支持的非 RL 直接重载；R2 移除该 guard。这是明确功能拒绝，应标 MUST。结论不扩展到强制 NZ 的 310P，也不声称 RL 配置默认同样失败。见 [默认值/转换/guard 证据集合](./audit/evidence/high_risk_v030.json)。

## 3. 候选清洗与新增标注

### 3.1 原 21 条待决候选

| 最终处置 | 数量 | 条目 |
|---|---:|---|
| 纳入 GT | 13 | 原 12 条晋升 + `AUD-033`；其中 `AUD-044` 为 MUST |
| 合并同一根因 | 1 | `AUD-053` 合入 `pr-23444:GT-1`，增加合法替代位置；仍服从 H-7 排除静态评分 |
| 有明确反证 | 3 | `AUD-037` 默认测试耗时回退；`AUD-040` SFA 填充/裁剪；`AUD-041` DCP capability 门禁 |
| 撤回错误标注 | 1 | `AUD-034` 路径错误，未把修正后的覆盖疑问判假 |
| 排除无支持的偏好 | 1 | `AUD-035` 文件起始 BOM，无具体解析/CI 故障证据 |
| 不支持所需触发条件 | 1 | `AUD-050` Step5 几何升级提议 |
| 保留证据暂缓 | 1 | `AUD-036` 缺固定下游契约与后果 |

BOM 在 YAML 文档开头本身合法，不能仅凭字节变化给必修或 NIT；参见 [YAML 1.2.2 §5.2](https://yaml.org/spec/1.2.2/#52-character-encodings)。`AUD-044` 的证据则足以升级：INT8 未被 connector guard 拒绝，K/scale 交错布局形成不连续 stride，原生 OffloadingConnector 在多个内核 block 合并时触发自身 `ValueError`。结论限于该原生 connector 的已证明路径，不扩展成所有 offloading 方式都失败。

54 项历史审计池包括已在 v0.2 应用的 32 项、撤回的 1 项及本轮上述 21 项；全部有处置，但其中暂缓项不能描述成“54 项全部真伪已证”。见 [candidate_findings.yaml](./audit/candidate_findings.yaml)。

### 3.2 额外新增的 10 条 GT

除 13 条原候选晋升外，新添以下 10 条；其中 FA3 是现有 GT 复核过程中拆出的独立根因，其余 9 条来自原 Astra `new_findings` 列表。

| Case / GT | 缺陷 | 定级 / R2 |
|---|---|---|
| `pr-20508:GT-3` | bugfix RN 不描述用户症状，与同 fragment 的 performance 条目分开 | SHOULD / 无 R2 |
| `pr-21444:GT-3` | FA3 0.5.0 受支持自动路由进入已知不兼容的图捕获路径 | MUST / open |
| `pr-21678:GT-2` | gate fixture 错造为 `[B,T,HV,HEAD_DIM]`，实际调用契约为 `[B,T,HV]` | SHOULD / 无 R2 |
| `pr-21934:GT-5` | `workflow_ref` 跨事件变化，不能实现同 PR 共享并发组 | SHOULD / open |
| `pr-21934:GT-6` | 重跑复用 run ID，请求号不含 attempt，可能关联旧 downstream 结果 | SHOULD / open |
| `pr-21934:GT-7` | 发现阶段仅查最新 15 个 run，无翻页，可能一直找不到已完成请求 | SHOULD / open |
| `pr-22172:GT-6` | 扩展 graph 分支时丢失 eager 选择断言 | SHOULD / resolved |
| `pr-22191:GT-3` | `scale_cache` 文档漏掉末尾 singleton 维，与本地校验冲突 | SHOULD / 无 R2 |
| `pr-22493:GT-4` | 默认 BF16 mode-1 的合法 direct reload 被拒 | MUST / resolved |
| `pr-23444:GT-2` | 未加引号的 heredoc 先执行 YAML 注释内的反引号命令替换 | SHOULD / open |

三个 CI 缺陷均由 R1 新建 workflow 引入。官方契约分别确认 [`workflow_ref` 含 ref](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#github-context)、[run ID 重试不变而 attempt 递增](https://docs.github.com/en/actions/reference/workflows-and-actions/variables#default-environment-variables)、[省略 page 为第一页](https://docs.github.com/en/rest/actions/workflow-runs#list-workflow-runs-for-a-repository)。它们是有边界的辅助 CI 可靠性问题，不声称下载内容损坏或每次重试必然失败。已绑定 `run_of` 的任务不会因后续移出第一页而丢失。

heredoc 问题发生在 shell 展开阶段，YAML 注释不能保护反引号；参见 [GNU Bash Here Documents](https://www.gnu.org/software/bash/manual/bash.html#Here-Documents)。DP=2 与单角色示例的矛盾在 base 已存在，未按本 PR 新缺陷纳入。

完整新发现处置见 [new_findings_adjudication_v030.yaml](./audit/new_findings_adjudication_v030.yaml)：Astra 的 19 条中，9 条纳入、1 条并入已有缺陷的支持证据、1 条因 protocol-only 排除、1 条因问题早已存在排除、7 条保留提议并暂缓。暂缓内容包括性能取舍、未证明支持的配置、cache 生命周期影响、更宽的原生测试矩阵、集体通信生产后果和外部端口契约，均记录补证条件。

### 3.3 修正已有标签与锚点

- `pr-23045:GT-1` 从 `[258,265]` 改为 `[343,348]`，回到逐层重复调用处；原位置是逐步 metadata 调用，偏差超过评分器 ±40 窗口。
- `pr-22405:GT-1` 移除“共享 communicator clamp”解释；源码确读取层自身 kwargs，实际问题是早返回未编码 SWIGLUSTEP 语义，R2 fallback 扩大解决它。
- `pr-21444` 修正 R2 合成回复及状态；`pr-22191` 修正 summary 残留行号；`pr-22752` 统一实际文件/类路径说明。
- `pr-23444` 同一问题的表格与注释位置以 secondary anchors 合并，不重复计召回。
- 全量 mock 还发现三个范围起点不在可评论 hunk 内，最终主锚点收窄为 `pr-22172:GT-6 [106,108]`、`pr-23444:GT-2 [385,388]`、`pr-23459:GT-4 [838,839]`。初次观测保留在 [initial_mock_anchor_check.json](./audit/validation/initial_mock_anchor_check.json)。

## 4. 原多 Agent 汇总中需要纠正的统计解释

原始 21 对投票的精确标签一致率确为 **18/21 = 85.7%**。原“方向一致率 19/21 = 90.5%”没有清楚处理弃权及降级 NIT。

本轮显式采用：`PROMOTE`、`REVISE_SEVERITY`、`MERGE_WITH_EXISTING_GT` 为接受方向，`REJECT` 为拒绝，`NEEDS_HUMAN` 不强行二值化。得到 **18/20 = 90.0%，另 1 项弃权**。该映射只量化处置方向，不代表双方定级相同，更不代表正确率。

两份原始 `new_findings` 列表实际相交 **3 项**：RN 症状、scale 形状文档、长 diff 中的硬件 profile 规则。heredoc 是 Astra 闭卷列表出现、Sol 在已有材料中复核确认，不能再算第四个双盲独立发现。原始日志自报的模型/provider 身份及盲评过程未额外做独立认证。

“高召回深挖手”“高精度守门员”“3/3 零幻觉”最多是观察性描述，不能作为稳定模型比较：样本仅 15 个被挑选 PR，19 与 3 个提报的机会数不同，完整缺陷全集未知，规则知识和可读上游上下文也不同。正式比较应在相同冻结输入、预算、权限、策略和未知 holdout 下进行多次运行。

## 5. 评分器与可复现性修正

### 5.1 阻断可信度与缺陷存在性分开

旧 MUST Precision 会把“发现一个真实 SHOULD，却报 MUST”算为 TP。新版 `must_fix_precision` 仅对真正 MUST 的匹配或人工明确确认 MUST 的 bonus 给分；旧含义保留为 `must_fix_defect_precision`。同时提供 exact 指标，因为主 Precision/Recall 仍允许 PARTIAL。

例如：真实问题只是 RN 无实测，但模型称必须阻断，则“问题存在”可以为真，“阻断合理”仍为假。这个区分直接影响维护者是否愿意信任自动门禁。

### 5.2 协议诚实度使用原始输出

执行器会对截断结果强制 `coverage_complete:false`。若只检查最终 state，模型即使自称完整也会被算诚实。新版分开检查原始解析输出的 `truncation_honesty_rate` 和兜底 `truncation_guard_rate`，仅以实际/预期截断用例为分母。锁定阈值是 **80,000 字符**，不是严格的 80KB 字节数。

### 5.3 匹配与多轮状态

匹配改为确定性一对一优化，先最大化 EXACT 数，再最大化 PARTIAL 数，避免贪心顺序丢掉可匹配 GT。支持次要锚点，缺文件标注的空行范围不会跨任意文件命中。

R2 运行/解析失败时保留应核验分母、正确更新计零；不再把缺失结果默认为成功。Natural R2 使用真实 carried finding ID 对应 GT，未在 R1 发现的 GT 单列 `unseeded_gts`，不冒充错误 keep-open。Seeded 与 natural 模式不可混作 A/B。

未匹配预测和粗粒度 known-FP 命中保持 provisional，等待语义审查；不能把 closed-world GT 的不完备当成模型错误。当前人工 overrides 主要处理 unmatched finding，已匹配 TP 的语义误判仍需直接审核明细。

### 5.4 运行、评分和比较均固定输入

运行记录数据 YAML、可信脚本、完整 KB、runner/schema/git_utils、模型/命令与模式指纹；每回合记录源码 SHA、完整/截断 diff 和 prompt 哈希。失败缓存会重跑，数据或规则变化后的缓存不会默默复用。scorer 验证实际 case 集、重复次数与 run ID，不能复制一个 JSON 替代缺失样本凑数。

matching contract 另记录 scorer 实现，以及裁判模型、规范化端点身份哈希和 judge prompt 哈希，不记录 key 或明文端点。不同裁判/提示不能生成伪装成同条件的 A/B 差值。覆盖文件 hash 记录在评分 provenance，但不同 run 可有各自审查结果。

已固定历史运行契约 `30c29915a28eea281292649d1c308489ac8acf35`；最新 upstream HEAD 已删除 `MAX_DIFF_CHARS` 并改变 `merge_findings`，因此 README 中“零线上偏差”承诺已删除。未来迁移新版生产脚本需要新 contract 和独立验证，不能悄悄换 HEAD。

## 6. 验证结果与实际边界

| 验证 | 实际结果 |
|---|---|
| Python 回归测试 | **46 passed**；1 条外部 anyio 插件的 pytest 弃用提醒 |
| 全数据完整性 | **49 cases、0 errors、6 warnings、62 个有效规则 ID** |
| 6 条 warning | 有意缺失的 release-note 文件路径：16012、22172、22493、22517、22742、23045 |
| manifest | 派生统计与 49 个实际 case 文件及哈希一致 |
| runtime | 锁定 commit 的 15 个可信文件哈希一致 |
| 全量 mock | **49 次 R1 + 26 次 R2**，无运行/解析失败 |
| 最终 mock 计分 | **112/112 EXACT**，**88/88 R2 更新正确**；R1/R2 verdict、行锚点、规则引用、两个截断用例协议检查均符合预期 |
| 高风险 CPU 探针 | 原函数控制流、默认 mode-1 分支及两轮 FA3 快照同步条件检查通过；不替代真实 NPU 运行 |
| workflow 模板 | YAML、7 段 Bash 及 lock 读取逻辑检查通过；未执行真实 Actions 或 GitCode 认证 |
| 上游工作树 | `vllm-ascend` 工作树保持无改动，仅补齐历史 Git 对象 |

完整命令/退出码/日志哈希在 [audit/validation_v030.json](./audit/validation_v030.json)，模拟报告在 [mock_v030_report.md](./audit/mock_v030_report.md)。模拟输出有意使用 GT，因此表中的 100% **不是任何模型的能力成绩**；耗时也不是模型延迟。

此外，外部 doc-quality 标准包固定 revision 但未在本次环境取得。真实模型运行会在该域激活且 registry 不可用时提前失败；mock 可用不代表完整外部规则已验证。`git archive` 只是源码目录隔离，不能替代执行 agent 的文件系统与网络访问控制，正式评测需要防止读取 GT/审计材料。

## 7. 如何把它用于后续决策

### 7.1 分开看产品代码缺陷、规则合规和协议能力

保留三个清楚的观察面：一般正确性/运行行为、checklist 合规、协议与多轮核验。60/112 个静态 GT 的主规则属于 checklist；52/112 为 general，但 general 也可能是文档或测试正确性，不应等同于 52 条生产崩溃。先看 MUST 的 exact precision、误拦截、失败数量，再解释总体召回。

### 7.2 以 PR 为主要统计单位，避免密集样本支配结论

`pr-23538` 一例包含 17 条 GT，占本版静态 GT 的约 15.2%；同一 PR 的这些发现不应当成 17 个独立实验。当前工具提供 case-run 微平均和分层明细，后续正式实验建议补 PR 宏平均与按 PR 聚类的 bootstrap 区间，并按领域展示差异。repeats 用来估计同一输入波动，不能虚增独立样本量。

### 7.3 纯净对照不足以证明原来的准出阈值

9 个纯净对照中一次误拦就是 11.1%。即使全部不拦，在独立同分布二项模型下，零事件单侧 95% 上界为 `1 - 0.05^(1/9) ≈ 28.3%`。若希望在相同理想假设下把上界压到 8% 以下，至少需要 36 个独立、零误拦的对照；定向选择的数据还需要额外考虑代表性，不能只补数量。

### 7.4 下一版首先建立不参与调参的评测条件

优先补独立纯净 PR、非阻断真实问题、固定依赖契约与边界组合；按时间/模块分割开发集和 holdout；冻结 GT、规则、裁判、可见文件与工具预算后再跑真实模型。模型新增发现应由统一流程回补全部参评结果，并发布新数据版本，避免“谁提报谁受益”的循环。

这些是后续真实实验的条件。本次已完成授权范围内的数据清洗、全部委托裁决、工具修复、证据保存及离线验证。
