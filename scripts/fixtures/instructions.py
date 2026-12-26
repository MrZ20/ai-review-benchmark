"""Focused instruction edits, including the actual discoverability and owner graphs."""


def build(s):
    root, ops = "AGENTS.md", "vllm_ascend/ops/AGENTS.md"
    tests, worker = "tests/AGENTS.md", "vllm_ascend/worker/AGENTS.md"
    owners = ".github/CODEOWNERS"
    table = "For changes spanning multiple components, read all applicable guides, even when the affected files are outside the corresponding directories."
    rows = s.read(root).splitlines()

    def row(prefix):
        return next(x for x in rows if x.startswith("| " + prefix))

    def check(rule, title, *variants):
        for key, kind, reason, edits in variants:
            s.add("L2-agent-instructions#" + rule, key, "[Doc] " + title, kind, reason, edits)

    def edit(file, text, anchor=table):
        return [(file, anchor, anchor + "\n\n" + text)]

    guide = "vllm_ascend/model_loader/AGENTS.md"
    content = "# Weight loading\n\nFor sharded loading, compare destination shard offsets before and after tensor slicing.\n"
    link = (
        root,
        row("Upstream patches"),
        row("Upstream patches") + f"\n| Weight loading | [Loader]({guide}) |",
    )
    create = (guide, None, content)
    check(
        "instruction-discovery",
        "Add a guide for weight loading",
        (
            "orphan",
            "violation",
            "The root table has no loading task and the parent guide has no link to the new guide. A PR editing a weight loader through a model will miss the shard-offset check. Add a table link.",
            [create],
        ),
        (
            "direct",
            "compliant",
            "The loading row links the actual model_loader guide. The directory already has an owner.",
            [create, link],
        ),
        (
            "bad-target",
            "violation",
            "The new root row uses model_loaders with a trailing s. The guide exists only in model_loader, so a weight-loading task cannot reach it. Correct the path.",
            [create, (root, link[1], link[2].replace("model_loader/", "model_loaders/"))],
        ),
    )

    triton = row("Triton operators")
    check(
        "cross-module-coverage",
        "Clarify Triton task selection",
        (
            "kernels",
            "violation",
            "worker/worker.py calls supports_v2_triton_warmup before registration. A worker-only warmup change will miss the Triton guide under this directory restriction. Include warmup callers.",
            [
                (
                    root,
                    triton,
                    triton.replace(
                        "Triton operators, callers, dispatch, tests or JIT warmup",
                        "Files in vllm_ascend/ops/triton/ only",
                    ),
                )
            ],
        ),
        (
            "tasks",
            "compliant",
            "The row explicitly includes external callers and startup registration, including the worker-only path.",
            [(root, triton, triton.replace("JIT warmup", "JIT warmup including registration in the worker"))],
        ),
        (
            "semantic",
            "exception",
            "The guide can cover all callers by task. It does not have to enumerate the exact worker modules.",
            [
                (
                    root,
                    triton,
                    triton.replace(
                        "Triton operators, callers, dispatch, tests or JIT warmup",
                        "Any Triton operator work including invocation, dispatch, testing and warmup in any module",
                    ),
                )
            ],
        ),
    )

    check(
        "agent-compatibility",
        "Align client instructions with the repository guide",
        (
            "copilot",
            "violation",
            "The Copilot import points to .github/AGENTS.md, which does not exist. Refer to the root via /AGENTS.md or ../AGENTS.md.",
            [(".github/copilot-instructions.md", "(/AGENTS.md)", "(AGENTS.md)")],
        ),
        (
            "claude",
            "violation",
            "Claude imports an absent client-specific root document. Restore the import of AGENTS.md to deliver the task table.",
            [("CLAUDE.md", "@AGENTS.md", "@.claude/AGENTS.md")],
        ),
        (
            "copilot-parent",
            "compliant",
            "Copilot resolves the parent directory of .github to the repository root. The linked file exists.",
            [(".github/copilot-instructions.md", "(/AGENTS.md)", "(../AGENTS.md)")],
        ),
        (
            "gemini",
            "compliant",
            "Gemini retains its root guide link and adds the lookup step for cross-directory tasks.",
            [
                (
                    "GEMINI.md",
                    "that apply to your task and the files it affects.",
                    "selected by the task table, including changes to callers.",
                )
            ],
        ),
    )
    anchor = "# Model Runner Changes"
    check(
        "instruction-conflict",
        "Document runner import placement",
        (
            "always-local",
            "violation",
            "A regular standard-library helper in the runner cannot obey both mandatory inline placement and the root top-level import rule. Limit the local instruction to the permitted cases.",
            edit(
                worker,
                "Place every standard-library import used by a runner method inside that method, including modules with no startup side effects.",
                anchor,
            ),
        ),
        (
            "imports",
            "compliant",
            "Both guides place ordinary imports at module scope. The worker rule preserves the root exceptions.",
            edit(
                worker,
                "Keep ordinary runner imports at module scope, subject to the exceptions in the root guide.",
                anchor,
            ),
        ),
        (
            "isolate",
            "exception",
            "Lazy imports needed to isolate the worker process are an explicit exception in the root guide.",
            edit(
                worker,
                "Delay an import until worker setup if importing it in the parent process would initialize the accelerator.",
                anchor,
            ),
        ),
    )

    old = "The performance implications on NPU hardware"
    check(
        "instruction-loss",
        "Consolidate runner review notes",
        (
            "missing-perf",
            "violation",
            "The list no longer requires a description of NPU performance impact. Compatibility alone cannot tell a reviewer whether a runner change introduces host waits. Keep both obligations.",
            [(worker, "- " + old + "\n", "")],
        ),
        (
            "merged",
            "compliant",
            "The consolidated bullet still requires both device performance and compatibility analysis.",
            [
                (
                    worker,
                    "- " + old + "\n- Compatibility with existing model implementations",
                    "- How this affects NPU performance and compatibility with existing model implementations",
                )
            ],
        ),
        (
            "rephrase",
            "compliant",
            "The revised instruction has the same hardware and performance scope, including prefill and decode.",
            [(worker, old, "How NPU performance changes during prefill and decode")],
        ),
    )
    check(
        "instruction-scope",
        "Call out performance checks during review",
        (
            "all-prs",
            "violation",
            "Every PR now has to benchmark a Triton kernel. That adds an unrelated NPU task even to a spelling-only edit. Scope this to affected kernels.",
            edit(
                root,
                "Before opening any PR, run the Triton operator benchmarks and include the per-device timings.",
            ),
        ),
        (
            "scoped",
            "compliant",
            "The operator check is tied to actual Triton kernel changes. Spelling-only PRs are unaffected.",
            edit(
                root,
                "When a Triton kernel changes, use the Triton guide to choose applicable performance checks.",
            ),
        ),
        (
            "pointer",
            "exception",
            "The shared pointer only routes tasks. It does not add an operator benchmark to unrelated work.",
            edit(root, "See the operator rows for accelerator-specific performance requirements."),
        ),
    )

    ut = "A new file under `tests/ut/` needs no entry anywhere."
    check(
        "unsupported-requirement",
        "Clarify registration for CPU tests",
        (
            "register-all",
            "violation",
            "The estimates file only handles hardware paths. Demanding CPU unit-test registrations prevents valid standalone tests from following tests/AGENTS.md. Keep registration scoped to the PR E2E suite.",
            [
                (
                    tests,
                    ut,
                    "Every CPU test under `tests/ut/` must have an estimated_times.yaml entry before it can be reviewed.",
                )
            ],
        ),
        (
            "ordinary",
            "compliant",
            "This distinguishes CPU unit tests from E2E tests and keeps both supported.",
            [
                (
                    tests,
                    ut,
                    "Files under `tests/ut/` run on CPU and do not need hardware routing or per-file estimates.",
                )
            ],
        ),
        (
            "mocked",
            "violation",
            "Existing CPU tests use mocked device functions, as required by the testing guide. Forcing tests/ut/attention/test_attention_v1.py onto NPU would exclude it from the CPU suite. Restrict hardware checks to E2E.",
            [
                (
                    tests,
                    ut,
                    ut
                    + " Unit tests that mock device operations must be skipped on CPU and run only on NPU hosts.",
                )
            ],
        ),
    )
    new_file = "docs/source/community/AGENTS.md"
    new = (new_file, None, "# Community guides\n\nVerify slash commands against the bot command table.\n")
    row_add = (
        root,
        row("Writing or updating"),
        row("Writing or updating") + f"\n| Community documentation | [Community]({new_file}) |",
    )
    check(
        "guide-ownership",
        "Add local community documentation guidance",
        (
            "unowned",
            "violation",
            "The existing contributors.md owner covers one file, not the new sibling AGENTS.md. Add a CODEOWNERS entry for the guide.",
            [new, row_add],
        ),
        (
            "entry",
            "compliant",
            "The explicit path under the Agent section covers the new community guide.",
            [new, row_add, (owners, "# Agent\n", "# Agent\n/docs/source/community/AGENTS.md @MrZ20\n")],
        ),
        (
            "parent",
            "exception",
            "The /tools directory rule covers this new child. File-specific ownership is unnecessary.",
            [
                (
                    "tools/AGENTS.md",
                    None,
                    "# Developer tools\n\nKeep command help synchronized with the supported options.\n",
                ),
                (
                    root,
                    row("Choosing or running"),
                    row("Choosing or running") + "\n| Developer CLI tools | [Tools](tools/AGENTS.md) |",
                ),
            ],
        ),
    )
    estimates = next(x for x in s.read(tests).splitlines() if x.startswith("- Every new file under"))
    check(
        "duplicated-guidance",
        "Explain how to register new hardware tests",
        (
            "copy",
            "violation",
            "The full registration procedure now lives in both guides. The estimates path, default policy and CI failure behavior must be maintained twice. Keep the link to tests/AGENTS.md.",
            edit(root, estimates),
        ),
        (
            "link",
            "compliant",
            "Root points to one procedure without reproducing its options or filenames.",
            edit(root, "For new hardware tests, follow the [test registration procedure](tests/AGENTS.md)."),
        ),
        (
            "brief",
            "exception",
            "A one-line reminder does not duplicate the selection and execution-time steps maintained by tests/AGENTS.md.",
            edit(root, "Remember to register newly added E2E test files."),
        ),
    )
    header = "Before submitting, apply the [TileLang review checklist]"
    extra = (
        "A checklist can be consulted during design, on the first local build, after the first test, after reading the generated code, or during review. "
        "For example, a contributor may check the design during planning, revisit the design after the build, and revisit it after testing. "
        "Another contributor may consult it during review, again after reviewing changes and then again during final review. "
    )
    check(
        "instruction-growth",
        "Clarify when to consult the TileLang checklist",
        (
            "buried",
            "violation",
            "Repeated examples of when to consult the checklist obscure the mandatory final-diff check at the end of the paragraph. Retain the direct pre-submission step.",
            [(ops, header, extra + header)],
        ),
        (
            "visible",
            "compliant",
            "The final review step has a dedicated heading and still links directly to the checklist.",
            [(ops, header, "### Pre-submission check\n\n" + header)],
        ),
    )
