# 规则和样本覆盖

统计单位为一条规则或一个真实 PR。一个真实问题只归入一个主规则。下表的真实缺陷数包含首轮和复查新发现，同一个问题的状态更新不重复计数。空白领域可以增加真实 PR，规则 UT 仍独立评测。

## 真实 PR 分布

主题是样本的主分类。复查沿用同一个 PR。无已知问题指首轮没有确认的缺陷。

| 主分类 | PR | 无已知问题 | 有 MUST-FIX | 有复查 | 首轮缺陷 | 复查新增 |
|---|---:|---:|---:|---:|---:|---:|
| [agent-instructions](../../datasets/vllm-ascend/e2e/agent-instructions/) | 3 | 1 | 1 | 1 | 6 | 0 |
| [attention](../../datasets/vllm-ascend/e2e/attention/) | 6 | 1 | 3 | 2 | 13 | 1 |
| [ci](../../datasets/vllm-ascend/e2e/ci/) | 5 | 0 | 5 | 4 | 22 | 0 |
| [csrc](../../datasets/vllm-ascend/e2e/csrc/) | 4 | 1 | 2 | 2 | 6 | 1 |
| [distributed](../../datasets/vllm-ascend/e2e/distributed/) | 4 | 1 | 2 | 1 | 7 | 2 |
| [doc-quality](../../datasets/vllm-ascend/e2e/doc-quality/) | 5 | 3 | 1 | 2 | 5 | 0 |
| [external-interface](../../datasets/vllm-ascend/e2e/external-interface/) | 5 | 0 | 4 | 4 | 7 | 1 |
| [feature-guide](../../datasets/vllm-ascend/e2e/feature-guide/) | 4 | 2 | 2 | 0 | 2 | 0 |
| [graph-mode](../../datasets/vllm-ascend/e2e/graph-mode/) | 8 | 5 | 0 | 2 | 5 | 1 |
| [model-execution](../../datasets/vllm-ascend/e2e/model-execution/) | 7 | 3 | 4 | 3 | 13 | 4 |
| [model-tutorial](../../datasets/vllm-ascend/e2e/model-tutorial/) | 3 | 1 | 1 | 2 | 5 | 0 |
| [models](../../datasets/vllm-ascend/e2e/models/) | 5 | 0 | 2 | 3 | 8 | 2 |
| [patch](../../datasets/vllm-ascend/e2e/patch/) | 5 | 2 | 3 | 3 | 7 | 0 |
| [quantization](../../datasets/vllm-ascend/e2e/quantization/) | 6 | 0 | 5 | 5 | 13 | 4 |
| [release-note](../../datasets/vllm-ascend/e2e/release-note/) | 4 | 0 | 3 | 3 | 16 | 1 |
| [replay-ssm](../../datasets/vllm-ascend/e2e/replay-ssm/) | 4 | 0 | 2 | 2 | 8 | 1 |
| [rl](../../datasets/vllm-ascend/e2e/rl/) | 5 | 1 | 3 | 4 | 21 | 1 |
| [speculative-decoding](../../datasets/vllm-ascend/e2e/speculative-decoding/) | 6 | 1 | 5 | 3 | 16 | 1 |
| [tilelang](../../datasets/vllm-ascend/e2e/tilelang/) | 3 | 1 | 1 | 1 | 7 | 2 |
| [triton](../../datasets/vllm-ascend/e2e/triton/) | 8 | 0 | 6 | 3 | 17 | 0 |

## 规则覆盖

UT 的三个数量分别指应当报告、正常改动和适用例外。部分文档领域的单条规则引用了多条外部评估标准，使用 `--clause` 单独选择。每个链接指向相应测试清单，包含预期答案。

| 领域 | 规则 | 违规 | 合规 | 例外 | 真实缺陷 |
|---|---|---:|---:|---:|---:|
| L0 | [`general#claim-mismatch`](../../datasets/vllm-ascend/ut/L0/claim-mismatch.yaml) | 2 | 2 | 0 | 14 |
| L0 | [`general#concurrency-order`](../../datasets/vllm-ascend/ut/L0/concurrency-order.yaml) | 2 | 2 | 0 | 1 |
| L0 | [`general#contract-break`](../../datasets/vllm-ascend/ut/L0/contract-break.yaml) | 2 | 2 | 0 | 9 |
| L0 | [`general#logic-boundary`](../../datasets/vllm-ascend/ut/L0/logic-boundary.yaml) | 2 | 2 | 0 | 23 |
| L0 | [`general#runtime-crash`](../../datasets/vllm-ascend/ut/L0/runtime-crash.yaml) | 2 | 2 | 0 | 5 |
| L0 | [`general#silent-corruption`](../../datasets/vllm-ascend/ut/L0/silent-corruption.yaml) | 2 | 2 | 0 | 7 |
| L0 | [`general#state-lifecycle`](../../datasets/vllm-ascend/ut/L0/state-lifecycle.yaml) | 2 | 2 | 0 | 2 |
| L0 | [`general#test-validity`](../../datasets/vllm-ascend/ut/L0/test-validity.yaml) | 2 | 2 | 0 | 14 |
| L1 | [`L1#codeowners-new-files`](../../datasets/vllm-ascend/ut/L1/codeowners-new-files.yaml) | 1 | 1 | 2 | 1 |
| L1 | [`L1#comment-why`](../../datasets/vllm-ascend/ut/L1/comment-why.yaml) | 1 | 1 | 1 | 0 |
| L1 | [`L1#commit-format`](../../datasets/vllm-ascend/ut/L1/commit-format.yaml) | 4 | 1 | 1 | 31 |
| L1 | [`L1#english`](../../datasets/vllm-ascend/ut/L1/english.yaml) | 3 | 1 | 2 | 0 |
| L1 | [`L1#model-registry-pattern`](../../datasets/vllm-ascend/ut/L1/model-registry-pattern.yaml) | 2 | 2 | 0 | 0 |
| L1 | [`L1#model-runner-justified`](../../datasets/vllm-ascend/ut/L1/model-runner-justified.yaml) | 2 | 2 | 1 | 0 |
| L1 | [`L1#no-bloated-ut`](../../datasets/vllm-ascend/ut/L1/no-bloated-ut.yaml) | 4 | 2 | 0 | 0 |
| L1 | [`L1#no-cpu-transfer-hot-path`](../../datasets/vllm-ascend/ut/L1/no-cpu-transfer-hot-path.yaml) | 2 | 2 | 1 | 0 |
| L1 | [`L1#no-item-sync`](../../datasets/vllm-ascend/ut/L1/no-item-sync.yaml) | 2 | 1 | 1 | 0 |
| L1 | [`L1#no-magic-numbers`](../../datasets/vllm-ascend/ut/L1/no-magic-numbers.yaml) | 1 | 1 | 2 | 0 |
| L1 | [`L1#no-model-branch`](../../datasets/vllm-ascend/ut/L1/no-model-branch.yaml) | 2 | 1 | 1 | 0 |
| L1 | [`L1#no-new-globals`](../../datasets/vllm-ascend/ut/L1/no-new-globals.yaml) | 2 | 1 | 1 | 2 |
| L1 | [`L1#no-silent-none`](../../datasets/vllm-ascend/ut/L1/no-silent-none.yaml) | 2 | 1 | 2 | 0 |
| L1 | [`L1#patch-justified`](../../datasets/vllm-ascend/ut/L1/patch-justified.yaml) | 2 | 1 | 1 | 0 |
| L1 | [`L1#perf-measured`](../../datasets/vllm-ascend/ut/L1/perf-measured.yaml) | 3 | 1 | 1 | 0 |
| L1 | [`L1#release-note`](../../datasets/vllm-ascend/ut/L1/release-note.yaml) | 2 | 1 | 1 | 0 |
| L1 | [`L1#reuse-upstream`](../../datasets/vllm-ascend/ut/L1/reuse-upstream.yaml) | 2 | 2 | 0 | 1 |
| L1 | [`L1#simplify-conditions`](../../datasets/vllm-ascend/ut/L1/simplify-conditions.yaml) | 2 | 2 | 0 | 1 |
| L1 | [`L1#tests-run`](../../datasets/vllm-ascend/ut/L1/tests-run.yaml) | 2 | 2 | 1 | 0 |
| L1 | [`L1#top-level-imports`](../../datasets/vllm-ascend/ut/L1/top-level-imports.yaml) | 1 | 1 | 2 | 1 |
| L1 | [`L1#upstream-pr`](../../datasets/vllm-ascend/ut/L1/upstream-pr.yaml) | 2 | 1 | 1 | 0 |
| L1 | [`L1#workaround-sunset`](../../datasets/vllm-ascend/ut/L1/workaround-sunset.yaml) | 3 | 1 | 1 | 2 |
| agent-instructions | [`L2-agent-instructions#agent-compatibility`](../../datasets/vllm-ascend/ut/L2/agent-instructions/agent-compatibility.yaml) | 2 | 2 | 0 | 0 |
| agent-instructions | [`L2-agent-instructions#cross-module-coverage`](../../datasets/vllm-ascend/ut/L2/agent-instructions/cross-module-coverage.yaml) | 1 | 1 | 1 | 0 |
| agent-instructions | [`L2-agent-instructions#duplicated-guidance`](../../datasets/vllm-ascend/ut/L2/agent-instructions/duplicated-guidance.yaml) | 1 | 1 | 1 | 0 |
| agent-instructions | [`L2-agent-instructions#guide-ownership`](../../datasets/vllm-ascend/ut/L2/agent-instructions/guide-ownership.yaml) | 1 | 1 | 1 | 0 |
| agent-instructions | [`L2-agent-instructions#instruction-conflict`](../../datasets/vllm-ascend/ut/L2/agent-instructions/instruction-conflict.yaml) | 1 | 1 | 1 | 1 |
| agent-instructions | [`L2-agent-instructions#instruction-discovery`](../../datasets/vllm-ascend/ut/L2/agent-instructions/instruction-discovery.yaml) | 2 | 1 | 0 | 0 |
| agent-instructions | [`L2-agent-instructions#instruction-growth`](../../datasets/vllm-ascend/ut/L2/agent-instructions/instruction-growth.yaml) | 1 | 1 | 0 | 0 |
| agent-instructions | [`L2-agent-instructions#instruction-loss`](../../datasets/vllm-ascend/ut/L2/agent-instructions/instruction-loss.yaml) | 1 | 2 | 0 | 0 |
| agent-instructions | [`L2-agent-instructions#instruction-scope`](../../datasets/vllm-ascend/ut/L2/agent-instructions/instruction-scope.yaml) | 1 | 1 | 1 | 0 |
| agent-instructions | [`L2-agent-instructions#unsupported-requirement`](../../datasets/vllm-ascend/ut/L2/agent-instructions/unsupported-requirement.yaml) | 2 | 1 | 0 | 1 |
| ci | [`L2-ci#comment-body-not-argv`](../../datasets/vllm-ascend/ut/L2/ci/comment-body-not-argv.yaml) | 1 | 2 | 0 | 0 |
| ci | [`L2-ci#concurrency-group`](../../datasets/vllm-ascend/ut/L2/ci/concurrency-group.yaml) | 2 | 1 | 0 | 1 |
| ci | [`L2-ci#container-contract`](../../datasets/vllm-ascend/ut/L2/ci/container-contract.yaml) | 1 | 1 | 1 | 0 |
| ci | [`L2-ci#e2e-needs-npu`](../../datasets/vllm-ascend/ut/L2/ci/e2e-needs-npu.yaml) | 2 | 1 | 0 | 0 |
| ci | [`L2-ci#known-flaky`](../../datasets/vllm-ascend/ut/L2/ci/known-flaky.yaml) | 1 | 1 | 1 | 0 |
| ci | [`L2-ci#main-snapshot-first`](../../datasets/vllm-ascend/ut/L2/ci/main-snapshot-first.yaml) | 1 | 1 | 1 | 0 |
| ci | [`L2-ci#minimize-job-count`](../../datasets/vllm-ascend/ut/L2/ci/minimize-job-count.yaml) | 1 | 1 | 1 | 0 |
| ci | [`L2-ci#persist-credentials-false`](../../datasets/vllm-ascend/ut/L2/ci/persist-credentials-false.yaml) | 2 | 1 | 0 | 2 |
| ci | [`L2-ci#select-tests-hints`](../../datasets/vllm-ascend/ut/L2/ci/select-tests-hints.yaml) | 2 | 1 | 0 | 1 |
| ci | [`L2-ci#self-hosted-bot-jobs`](../../datasets/vllm-ascend/ut/L2/ci/self-hosted-bot-jobs.yaml) | 2 | 1 | 0 | 0 |
| ci | [`L2-ci#skip-by-default-and-gate-triggers`](../../datasets/vllm-ascend/ut/L2/ci/skip-by-default-and-gate-triggers.yaml) | 2 | 1 | 0 | 3 |
| ci | [`L2-ci#untrusted-code-isolation`](../../datasets/vllm-ascend/ut/L2/ci/untrusted-code-isolation.yaml) | 1 | 1 | 1 | 1 |
| doc-quality | [`L2-doc-quality#upstream-rule`](../../datasets/vllm-ascend/ut/L2/doc-quality/upstream-rule.yaml) | 21 | 21 | 1 | 10 |
| external-interface | [`L2-external-interface#config-derive-automatically`](../../datasets/vllm-ascend/ut/L2/external-interface/config-derive-automatically.yaml) | 2 | 1 | 1 | 0 |
| external-interface | [`L2-external-interface#config-documentation`](../../datasets/vllm-ascend/ut/L2/external-interface/config-documentation.yaml) | 3 | 1 | 1 | 1 |
| external-interface | [`L2-external-interface#config-startup-validation`](../../datasets/vllm-ascend/ut/L2/external-interface/config-startup-validation.yaml) | 2 | 2 | 0 | 2 |
| external-interface | [`L2-external-interface#no-new-env-vars`](../../datasets/vllm-ascend/ut/L2/external-interface/no-new-env-vars.yaml) | 2 | 1 | 2 | 0 |
| feature-guide | [`L2-feature-guide#template-compliance`](../../datasets/vllm-ascend/ut/L2/feature-guide/template-compliance.yaml) | 37 | 38 | 15 | 1 |
| graph-mode | [`L2-graph-mode#async-scheduling`](../../datasets/vllm-ascend/ut/L2/graph-mode/async-scheduling.yaml) | 2 | 1 | 1 | 0 |
| graph-mode | [`L2-graph-mode#capture-invariants`](../../datasets/vllm-ascend/ut/L2/graph-mode/capture-invariants.yaml) | 2 | 1 | 1 | 1 |
| graph-mode | [`L2-graph-mode#defaults-and-fallbacks`](../../datasets/vllm-ascend/ut/L2/graph-mode/defaults-and-fallbacks.yaml) | 2 | 1 | 0 | 0 |
| graph-mode | [`L2-graph-mode#graph-breaks`](../../datasets/vllm-ascend/ut/L2/graph-mode/graph-breaks.yaml) | 3 | 1 | 1 | 0 |
| graph-mode | [`L2-graph-mode#graph-hooks`](../../datasets/vllm-ascend/ut/L2/graph-mode/graph-hooks.yaml) | 2 | 1 | 0 | 1 |
| graph-mode | [`L2-graph-mode#graph-recovery`](../../datasets/vllm-ascend/ut/L2/graph-mode/graph-recovery.yaml) | 3 | 1 | 1 | 0 |
| graph-mode | [`L2-graph-mode#hot-path`](../../datasets/vllm-ascend/ut/L2/graph-mode/hot-path.yaml) | 2 | 1 | 0 | 1 |
| graph-mode | [`L2-graph-mode#new-models`](../../datasets/vllm-ascend/ut/L2/graph-mode/new-models.yaml) | 1 | 1 | 1 | 0 |
| graph-mode | [`L2-graph-mode#ownership`](../../datasets/vllm-ascend/ut/L2/graph-mode/ownership.yaml) | 1 | 2 | 0 | 0 |
| graph-mode | [`L2-graph-mode#peak-memory`](../../datasets/vllm-ascend/ut/L2/graph-mode/peak-memory.yaml) | 1 | 1 | 1 | 0 |
| graph-mode | [`L2-graph-mode#replay-cost`](../../datasets/vllm-ascend/ut/L2/graph-mode/replay-cost.yaml) | 1 | 1 | 0 | 0 |
| graph-mode | [`L2-graph-mode#replay-inputs`](../../datasets/vllm-ascend/ut/L2/graph-mode/replay-inputs.yaml) | 2 | 2 | 1 | 0 |
| graph-mode | [`L2-graph-mode#replay-tests`](../../datasets/vllm-ascend/ut/L2/graph-mode/replay-tests.yaml) | 1 | 2 | 0 | 0 |
| graph-mode | [`L2-graph-mode#resource-sharing`](../../datasets/vllm-ascend/ut/L2/graph-mode/resource-sharing.yaml) | 1 | 1 | 1 | 0 |
| graph-mode | [`L2-graph-mode#runtime-mode`](../../datasets/vllm-ascend/ut/L2/graph-mode/runtime-mode.yaml) | 2 | 2 | 0 | 0 |
| graph-mode | [`L2-graph-mode#simplicity`](../../datasets/vllm-ascend/ut/L2/graph-mode/simplicity.yaml) | 1 | 1 | 1 | 0 |
| graph-mode | [`L2-graph-mode#startup-cost`](../../datasets/vllm-ascend/ut/L2/graph-mode/startup-cost.yaml) | 2 | 1 | 0 | 0 |
| graph-mode | [`L2-graph-mode#stream-order`](../../datasets/vllm-ascend/ut/L2/graph-mode/stream-order.yaml) | 3 | 1 | 1 | 0 |
| graph-mode | [`L2-graph-mode#upstream-config`](../../datasets/vllm-ascend/ut/L2/graph-mode/upstream-config.yaml) | 1 | 1 | 1 | 0 |
| model-execution | [`L2-exec#310p-containment`](../../datasets/vllm-ascend/ut/L2/model-execution/310p-containment.yaml) | 1 | 1 | 1 | 0 |
| model-execution | [`L2-exec#310p-parity`](../../datasets/vllm-ascend/ut/L2/model-execution/310p-parity.yaml) | 1 | 1 | 1 | 0 |
| model-execution | [`L2-exec#attention-positional`](../../datasets/vllm-ascend/ut/L2/model-execution/attention-positional.yaml) | 2 | 2 | 0 | 0 |
| model-execution | [`L2-exec#hardware-profile`](../../datasets/vllm-ascend/ut/L2/model-execution/hardware-profile.yaml) | 1 | 1 | 0 | 0 |
| model-execution | [`L2-exec#override-contract`](../../datasets/vllm-ascend/ut/L2/model-execution/override-contract.yaml) | 2 | 2 | 0 | 1 |
| model-tutorial | [`L2-model-tutorial#template-compliance`](../../datasets/vllm-ascend/ut/L2/model-tutorial/template-compliance.yaml) | 54 | 54 | 9 | 0 |
| patch | [`L2-patch#behavior-audit`](../../datasets/vllm-ascend/ut/L2/patch/behavior-audit.yaml) | 2 | 1 | 1 | 0 |
| patch | [`L2-patch#catalog-entry`](../../datasets/vllm-ascend/ut/L2/patch/catalog-entry.yaml) | 2 | 2 | 0 | 3 |
| patch | [`L2-patch#deprecated-channel`](../../datasets/vllm-ascend/ut/L2/patch/deprecated-channel.yaml) | 2 | 2 | 0 | 0 |
| patch | [`L2-patch#minimal-target`](../../datasets/vllm-ascend/ut/L2/patch/minimal-target.yaml) | 1 | 1 | 1 | 0 |
| patch | [`L2-patch#registered`](../../datasets/vllm-ascend/ut/L2/patch/registered.yaml) | 2 | 2 | 0 | 0 |
| patch | [`L2-patch#sunset-issue`](../../datasets/vllm-ascend/ut/L2/patch/sunset-issue.yaml) | 2 | 1 | 1 | 2 |
| patch | [`L2-patch#upstream-plan`](../../datasets/vllm-ascend/ut/L2/patch/upstream-plan.yaml) | 1 | 1 | 1 | 0 |
| release-note | [`L2-rn#breaking-migration`](../../datasets/vllm-ascend/ut/L2/release-note/breaking-migration.yaml) | 2 | 1 | 0 | 3 |
| release-note | [`L2-rn#bugfix-symptom`](../../datasets/vllm-ascend/ut/L2/release-note/bugfix-symptom.yaml) | 2 | 1 | 0 | 3 |
| release-note | [`L2-rn#cancelled-pr-fragment`](../../datasets/vllm-ascend/ut/L2/release-note/cancelled-pr-fragment.yaml) | 2 | 1 | 0 | 0 |
| release-note | [`L2-rn#fragment-required`](../../datasets/vllm-ascend/ut/L2/release-note/fragment-required.yaml) | 2 | 1 | 1 | 36 |
| release-note | [`L2-rn#no-fragment-for-internal`](../../datasets/vllm-ascend/ut/L2/release-note/no-fragment-for-internal.yaml) | 1 | 1 | 1 | 1 |
| release-note | [`L2-rn#perf-scenario`](../../datasets/vllm-ascend/ut/L2/release-note/perf-scenario.yaml) | 2 | 1 | 0 | 10 |
| release-note | [`L2-rn#user-language`](../../datasets/vllm-ascend/ut/L2/release-note/user-language.yaml) | 2 | 1 | 0 | 1 |
| release-note | [`L2-rn#yaml-format`](../../datasets/vllm-ascend/ut/L2/release-note/yaml-format.yaml) | 3 | 1 | 0 | 0 |
| replay-ssm | [`L2-replay-ssm#added-complexity`](../../datasets/vllm-ascend/ut/L2/replay-ssm/added-complexity.yaml) | 3 | 1 | 0 | 0 |
| replay-ssm | [`L2-replay-ssm#algorithm-selection`](../../datasets/vllm-ascend/ut/L2/replay-ssm/algorithm-selection.yaml) | 3 | 1 | 1 | 0 |
| replay-ssm | [`L2-replay-ssm#operator-ownership`](../../datasets/vllm-ascend/ut/L2/replay-ssm/operator-ownership.yaml) | 3 | 1 | 1 | 0 |
| replay-ssm | [`L2-replay-ssm#performance-evidence`](../../datasets/vllm-ascend/ut/L2/replay-ssm/performance-evidence.yaml) | 2 | 1 | 0 | 0 |
| replay-ssm | [`L2-replay-ssm#pinned-upstream`](../../datasets/vllm-ascend/ut/L2/replay-ssm/pinned-upstream.yaml) | 2 | 2 | 0 | 0 |
| replay-ssm | [`L2-replay-ssm#reuse-operator-interface`](../../datasets/vllm-ascend/ut/L2/replay-ssm/reuse-operator-interface.yaml) | 2 | 2 | 0 | 0 |
| replay-ssm | [`L2-replay-ssm#state-contract`](../../datasets/vllm-ascend/ut/L2/replay-ssm/state-contract.yaml) | 4 | 1 | 1 | 0 |
| replay-ssm | [`L2-replay-ssm#terminology`](../../datasets/vllm-ascend/ut/L2/replay-ssm/terminology.yaml) | 2 | 1 | 0 | 0 |
| replay-ssm | [`L2-replay-ssm#test-reuse`](../../datasets/vllm-ascend/ut/L2/replay-ssm/test-reuse.yaml) | 2 | 2 | 0 | 4 |
| rl | [`L2-rl#batch-invariance`](../../datasets/vllm-ascend/ut/L2/rl/batch-invariance.yaml) | 2 | 2 | 0 | 0 |
| rl | [`L2-rl#derived-refresh`](../../datasets/vllm-ascend/ut/L2/rl/derived-refresh.yaml) | 2 | 2 | 0 | 0 |
| rl | [`L2-rl#e2e-model-registration`](../../datasets/vllm-ascend/ut/L2/rl/e2e-model-registration.yaml) | 2 | 2 | 0 | 2 |
| rl | [`L2-rl#e2e-transaction-reuse`](../../datasets/vllm-ascend/ut/L2/rl/e2e-transaction-reuse.yaml) | 2 | 1 | 1 | 0 |
| rl | [`L2-rl#feature-scope`](../../datasets/vllm-ascend/ut/L2/rl/feature-scope.yaml) | 2 | 2 | 0 | 0 |
| rl | [`L2-rl#model-adaptation`](../../datasets/vllm-ascend/ut/L2/rl/model-adaptation.yaml) | 2 | 1 | 1 | 0 |
| rl | [`L2-rl#packed-lifetime`](../../datasets/vllm-ascend/ut/L2/rl/packed-lifetime.yaml) | 3 | 2 | 0 | 1 |
| rl | [`L2-rl#pause-boundary`](../../datasets/vllm-ascend/ut/L2/rl/pause-boundary.yaml) | 1 | 2 | 1 | 0 |
| rl | [`L2-rl#quantized-update`](../../datasets/vllm-ascend/ut/L2/rl/quantized-update.yaml) | 2 | 2 | 0 | 1 |
| rl | [`L2-rl#regression-signal`](../../datasets/vllm-ascend/ut/L2/rl/regression-signal.yaml) | 2 | 2 | 0 | 1 |
| rl | [`L2-rl#reload-equivalence`](../../datasets/vllm-ascend/ut/L2/rl/reload-equivalence.yaml) | 2 | 2 | 0 | 1 |
| rl | [`L2-rl#routing-replay`](../../datasets/vllm-ascend/ut/L2/rl/routing-replay.yaml) | 2 | 2 | 0 | 0 |
| rl | [`L2-rl#sampling-mask`](../../datasets/vllm-ascend/ut/L2/rl/sampling-mask.yaml) | 2 | 2 | 0 | 0 |
| rl | [`L2-rl#sleep-ownership`](../../datasets/vllm-ascend/ut/L2/rl/sleep-ownership.yaml) | 3 | 1 | 1 | 0 |
| rl | [`L2-rl#sparse-update`](../../datasets/vllm-ascend/ut/L2/rl/sparse-update.yaml) | 3 | 1 | 1 | 0 |
| rl | [`L2-rl#staged-wake`](../../datasets/vllm-ascend/ut/L2/rl/staged-wake.yaml) | 3 | 2 | 0 | 0 |
| rl | [`L2-rl#target-draft-isolation`](../../datasets/vllm-ascend/ut/L2/rl/target-draft-isolation.yaml) | 2 | 2 | 0 | 0 |
| rl | [`L2-rl#targeted-change`](../../datasets/vllm-ascend/ut/L2/rl/targeted-change.yaml) | 2 | 2 | 0 | 0 |
| rl | [`L2-rl#trace-replay`](../../datasets/vllm-ascend/ut/L2/rl/trace-replay.yaml) | 2 | 2 | 0 | 0 |
| rl | [`L2-rl#training-consistency`](../../datasets/vllm-ascend/ut/L2/rl/training-consistency.yaml) | 3 | 2 | 0 | 0 |
| rl | [`L2-rl#transfer-contract`](../../datasets/vllm-ascend/ut/L2/rl/transfer-contract.yaml) | 3 | 2 | 0 | 0 |
| rl | [`L2-rl#transfer-order`](../../datasets/vllm-ascend/ut/L2/rl/transfer-order.yaml) | 2 | 2 | 0 | 1 |
| rl | [`L2-rl#transfer-staging`](../../datasets/vllm-ascend/ut/L2/rl/transfer-staging.yaml) | 2 | 1 | 1 | 0 |
| rl | [`L2-rl#update-lifecycle-reuse`](../../datasets/vllm-ascend/ut/L2/rl/update-lifecycle-reuse.yaml) | 2 | 1 | 1 | 0 |
| rl | [`L2-rl#update-reference`](../../datasets/vllm-ascend/ut/L2/rl/update-reference.yaml) | 2 | 2 | 0 | 1 |
| rl | [`L2-rl#update-visibility`](../../datasets/vllm-ascend/ut/L2/rl/update-visibility.yaml) | 2 | 2 | 0 | 0 |
| rl | [`L2-rl#weight-checker`](../../datasets/vllm-ascend/ut/L2/rl/weight-checker.yaml) | 2 | 1 | 1 | 0 |
| rl | [`L2-rl#weight-processing`](../../datasets/vllm-ascend/ut/L2/rl/weight-processing.yaml) | 2 | 1 | 1 | 0 |
| rl | [`L2-rl#weight-source`](../../datasets/vllm-ascend/ut/L2/rl/weight-source.yaml) | 2 | 2 | 0 | 1 |
| speculative-decoding | [`L2-speculative-decoding#ci-selection`](../../datasets/vllm-ascend/ut/L2/speculative-decoding/ci-selection.yaml) | 2 | 1 | 1 | 0 |
| speculative-decoding | [`L2-speculative-decoding#cross-layer-ownership`](../../datasets/vllm-ascend/ut/L2/speculative-decoding/cross-layer-ownership.yaml) | 3 | 1 | 0 | 0 |
| speculative-decoding | [`L2-speculative-decoding#dispatch-eligibility`](../../datasets/vllm-ascend/ut/L2/speculative-decoding/dispatch-eligibility.yaml) | 3 | 1 | 1 | 4 |
| speculative-decoding | [`L2-speculative-decoding#graph-stream`](../../datasets/vllm-ascend/ut/L2/speculative-decoding/graph-stream.yaml) | 2 | 1 | 1 | 0 |
| speculative-decoding | [`L2-speculative-decoding#pinned-upstream`](../../datasets/vllm-ascend/ut/L2/speculative-decoding/pinned-upstream.yaml) | 2 | 2 | 0 | 0 |
| speculative-decoding | [`L2-speculative-decoding#regression-assertion`](../../datasets/vllm-ascend/ut/L2/speculative-decoding/regression-assertion.yaml) | 2 | 2 | 0 | 0 |
| speculative-decoding | [`L2-speculative-decoding#reproducible-evidence`](../../datasets/vllm-ascend/ut/L2/speculative-decoding/reproducible-evidence.yaml) | 2 | 1 | 0 | 0 |
| speculative-decoding | [`L2-speculative-decoding#target-kv-reuse`](../../datasets/vllm-ascend/ut/L2/speculative-decoding/target-kv-reuse.yaml) | 3 | 2 | 0 | 0 |
| speculative-decoding | [`L2-speculative-decoding#unnecessary-mechanism`](../../datasets/vllm-ascend/ut/L2/speculative-decoding/unnecessary-mechanism.yaml) | 2 | 1 | 1 | 0 |
| speculative-decoding | [`L2-speculative-decoding#upstream-hook-reuse`](../../datasets/vllm-ascend/ut/L2/speculative-decoding/upstream-hook-reuse.yaml) | 3 | 2 | 0 | 0 |
| speculative-decoding-common | [`L2-speculative-decoding-common#baseline`](../../datasets/vllm-ascend/ut/L2/speculative-decoding-common/baseline.yaml) | 2 | 1 | 0 | 0 |
| speculative-decoding-common | [`L2-speculative-decoding-common#configuration-specific-optimization`](../../datasets/vllm-ascend/ut/L2/speculative-decoding-common/configuration-specific-optimization.yaml) | 2 | 1 | 1 | 0 |
| speculative-decoding-common | [`L2-speculative-decoding-common#minimal-change`](../../datasets/vllm-ascend/ut/L2/speculative-decoding-common/minimal-change.yaml) | 2 | 2 | 0 | 0 |
| speculative-decoding-common | [`L2-speculative-decoding-common#oversized-conditional`](../../datasets/vllm-ascend/ut/L2/speculative-decoding-common/oversized-conditional.yaml) | 3 | 1 | 1 | 0 |
| speculative-decoding-common | [`L2-speculative-decoding-common#ownership`](../../datasets/vllm-ascend/ut/L2/speculative-decoding-common/ownership.yaml) | 2 | 1 | 0 | 0 |
| speculative-decoding-common | [`L2-speculative-decoding-common#redundant-validation`](../../datasets/vllm-ascend/ut/L2/speculative-decoding-common/redundant-validation.yaml) | 2 | 1 | 1 | 0 |
| speculative-decoding-common | [`L2-speculative-decoding-common#test-reuse`](../../datasets/vllm-ascend/ut/L2/speculative-decoding-common/test-reuse.yaml) | 2 | 1 | 0 | 1 |
| speculative-decoding-common | [`L2-speculative-decoding-common#validation`](../../datasets/vllm-ascend/ut/L2/speculative-decoding-common/validation.yaml) | 2 | 1 | 0 | 0 |
| tilelang | [`L2-tilelang#delivery-evidence`](../../datasets/vllm-ascend/ut/L2/tilelang/delivery-evidence.yaml) | 2 | 1 | 0 | 1 |
| tilelang | [`L2-tilelang#dispatch-contract`](../../datasets/vllm-ascend/ut/L2/tilelang/dispatch-contract.yaml) | 2 | 2 | 0 | 0 |
| tilelang | [`L2-tilelang#eligibility-ownership`](../../datasets/vllm-ascend/ut/L2/tilelang/eligibility-ownership.yaml) | 2 | 1 | 1 | 0 |
| tilelang | [`L2-tilelang#kernel-design`](../../datasets/vllm-ascend/ut/L2/tilelang/kernel-design.yaml) | 2 | 1 | 1 | 0 |
| tilelang | [`L2-tilelang#numerics`](../../datasets/vllm-ascend/ut/L2/tilelang/numerics.yaml) | 2 | 1 | 0 | 0 |
| tilelang | [`L2-tilelang#performance-evidence`](../../datasets/vllm-ascend/ut/L2/tilelang/performance-evidence.yaml) | 1 | 1 | 0 | 0 |
| tilelang | [`L2-tilelang#warmup-and-specialization`](../../datasets/vllm-ascend/ut/L2/tilelang/warmup-and-specialization.yaml) | 3 | 1 | 1 | 1 |
| tilelang | [`L2-tilelang#write-ownership`](../../datasets/vllm-ascend/ut/L2/tilelang/write-ownership.yaml) | 2 | 1 | 1 | 0 |
| triton | [`L2-triton#delivery-evidence`](../../datasets/vllm-ascend/ut/L2/triton/delivery-evidence.yaml) | 2 | 1 | 0 | 2 |
| triton | [`L2-triton#dispatch-contract`](../../datasets/vllm-ascend/ut/L2/triton/dispatch-contract.yaml) | 2 | 1 | 1 | 0 |
| triton | [`L2-triton#indexing`](../../datasets/vllm-ascend/ut/L2/triton/indexing.yaml) | 2 | 2 | 0 | 0 |
| triton | [`L2-triton#numerics`](../../datasets/vllm-ascend/ut/L2/triton/numerics.yaml) | 2 | 2 | 0 | 0 |
| triton | [`L2-triton#performance-evidence`](../../datasets/vllm-ascend/ut/L2/triton/performance-evidence.yaml) | 1 | 1 | 0 | 1 |
| triton | [`L2-triton#specialization`](../../datasets/vllm-ascend/ut/L2/triton/specialization.yaml) | 2 | 1 | 1 | 2 |
| triton | [`L2-triton#write-ownership`](../../datasets/vllm-ascend/ut/L2/triton/write-ownership.yaml) | 2 | 1 | 1 | 0 |
