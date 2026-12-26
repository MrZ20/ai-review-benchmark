# AI Review Benchmark

在同一份代码、规则和评判标准下比较代码审查工具。当前数据集为 [vLLM Ascend v1.0.0](datasets/vllm-ascend/)。可以调用 DSH、Codex、vLLM Ascend 的原生审查流程，也可以只导入其他工具的 JSON 结果。

| 测试集 | 测什么 | 规模 | 建议先看 |
|---|---|---|---|
| [UT](datasets/vllm-ascend/ut/) | 单条规则能否查出问题，能否放过正确写法和例外 | 169 条规则，885 个独立变更 | 按规则平均的平衡准确率、例外误报率 |
| [E2E](datasets/vllm-ascend/e2e/) | 完整 PR 中的真实缺陷、误报和多轮修复 | 100 个 PR，50 个有复查，共 150 份快照 | 缺陷召回率、精确率、误拦截和错误关闭 |

[按规则和领域看覆盖情况](audit/v1/coverage.md) · [选样与清洗](audit/v1/README.md) · [结果格式和评分](EVALUATION.md) · [草稿 PR 索引](datasets/vllm-ascend/ut/pulls.json)

两套测试分别出分。样本和答案公开，适合回归、定位规则缺口和比较版本。若要考查对未见过的代码的泛化能力，请另外保留未公开的样本。

## 第一次跑通

使用 Python 3.10 或更新版本、Git，在仓库根目录安装。数据和脚本使用可编辑安装，下面的命令不需要 GitHub 写权限。

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
bench validate
bench list ut --rule 'L1#commit-format'
bench list e2e --domain graph-mode
```

先跑六个提交格式样本。示例审查器直接检查标题和提交信息，无需模型密钥。下载按提交 SHA 固定，只读回放不会在 PR 下发评论。

```bash
bench fetch ut --rule 'L1#commit-format' --fixtures ../fixtures.git --upstream ../vllm.git
bench run ut --rule 'L1#commit-format' --fixtures ../fixtures.git --upstream ../vllm.git \
  --adapter custom --command "$PWD/.venv/bin/python $PWD/examples/commit_review.py" --out runs/format
bench evaluate --results runs/format --out reports/format
```

第一次评分会把需要判断语义的结果列为 `PENDING`。检查 `reports/format/audit.json`，对确实命中目标的项填写 `verdict` 为 `EXACT`、`gold` 为 `target` 和判断依据 `reason`，保存为 `reports/format/reviewed.json`。空结果无需填写。重新评分可使用原来的审查输出。

```bash
bench evaluate --results runs/format --human reports/format/reviewed.json --out reports/format-checked
```

## 真实 PR 与多轮复查

以 [#16012](https://github.com/vllm-project/vllm-ascend/pull/16012) 为例。此例涉及文档，`DOC_QUALITY_REPO` 指向你有权使用的 doc-quality 本地仓库，须包含 [lock.json](datasets/vllm-ascend/rules/lock.json) 指定的提交。只有命中文档技能的任务需要它。`fetch` 不会自动登录或下载该仓库。

```bash
bench fetch e2e --case pr-16012 --repo ../ascend.git --upstream ../vllm.git
bench prepare e2e pr-16012 --round 1 --repo ../ascend.git --upstream ../vllm.git \
  --skills "$DOC_QUALITY_REPO" --out runs/input-16012
bench run e2e --case pr-16012 --mode both --adapter codex \
  --repo ../ascend.git --upstream ../vllm.git --skills "$DOC_QUALITY_REPO" --out runs/codex-16012
bench evaluate --results runs/codex-16012 --out reports/codex-16012
```

| 模式 | 复查时能看到的历史 | 适合回答的问题 |
|---|---|---|
| `first` | 只做首轮，默认模式 | 能找到多少问题 |
| `seeded` | 固定的首轮问题与能对应到这些问题的历史作者回复 | 给各工具相同的问题，能否判断哪些已修好 |
| `natural` | 被测工具自己首轮提出的问题 | 首轮漏掉的问题会怎样影响最终复查 |
| `both` | 共用一次首轮，分别跑两种复查 | 差距来自发现问题还是复查能力 |

`natural` 不会把历史线程强行关联到另一个工具生成的 ID。没有后续快照的 PR 只跑首轮。全量 `both` 共 200 个审查任务，仍然是 100 个不同的 PR。

## 切换工具

| `--adapter` | 接入 |
|---|---|
| `custom` | 指定 `--command`。可执行文件使用绝对路径，运行目录就是独立输入包。读取 `BENCH_INPUT`，写入 `BENCH_RESULT`。可选 `BENCH_MODEL`。 |
| `codex` | 安装并登录支持 `codex exec` 的 CLI。可用 `--model` 指定模型。 |
| `dsh` | 单 Agent 模式。使用 `DEEPSEEK_API_KEY`，或同时配置 `AI_REVIEW_API`、`AI_REVIEW_KEY` 与 `AI_REVIEW_MODEL`。 |
| `ascend` | 仅 E2E。`--runtime` 指向可信的 vllm-ascend 工作树，使用其中的脚本、提示词和配套工具。回放预处理、分工、审查和汇总，跳过在线鉴权与发布。 |

原生适配所需依赖见 [ascend.py](bench/ascend.py) 和 [对应镜像配方](https://github.com/vllm-project/vllm-ascend/blob/2fdcec757c9ff807020780fe0720b6ec6a23e7e1/.github/workflows/dockerfiles/Dockerfile.ai-review)。`--runtime` 与 `--repo` 分别提供被测实现和历史代码。前者须是工作树，后者可以是裸仓库。使用自己的命令时，请自行隔离进程，不给被测工具读取答案目录或写入远端的权限。

## 全量准备

```bash
bench fetch ut --fixtures ../fixtures.git --repo ../ascend.git --upstream ../vllm.git
bench fetch e2e --repo ../ascend.git --upstream ../vllm.git
bench validate --git --fixtures ../fixtures.git --repo ../ascend.git --upstream ../vllm.git
bench run e2e --mode both --adapter ascend --runtime ../vllm-ascend \
  --repo ../ascend.git --upstream ../vllm.git --skills "$DOC_QUALITY_REPO" --out runs/ascend-v1
```

`fetch` 可以复用已有仓库，也可以创建独立的裸仓库缓存。缓存可能随 Git 垃圾回收失效，重新执行 `fetch` 即可补齐。`run` 和 `evaluate` 每次使用新输出目录。可加 `--case`、`--rule` 或 `--domain` 缩小范围，UT 还可用 `--clause`。E2E 的 `--rule` 按已标注的缺陷筛选 PR，仍执行完整审查。评估误报时应包含无已知缺陷的对照组。

## 维护规则

```bash
bench sync-rules --repo ../vllm-ascend --ref origin/main --out runs/policy-next
```

查看 `impact.json` 中规则正文、上下文、路由和外部技能的变化，以及受影响的 UT 与 E2E。为新增规则补齐违规和合规样本，有明确例外时再补例外样本。复核受影响的真实 PR 后发布新版本。

## 运行框架测试

在已激活的虚拟环境中执行以下命令。原生适配器测试从 `ASCEND_TEST_RUNTIME` 读取固定提交的工作流脚本，用模拟结果验证审查流程，无需模型密钥或 NPU。

```bash
python -m pip install -e '.[dev]'
bench fetch ut --rule 'L1#commit-format' --fixtures ../fixtures.git --repo ../ascend.git --upstream ../vllm.git
ASCEND_TEST_RUNTIME=../ascend.git python -m pytest -q
bench validate --published
```
