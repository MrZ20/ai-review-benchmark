"""CI diffs are stored as inert files. No code from these samples is executed."""

import yaml


def build(s):
    workflows = ".github/workflows/"
    signal = workflows + "pr_refresh_ci_gate.yaml"
    review = workflows + "ai_review.yml"
    trigger = "    if: ${{ github.event.review.user.type != 'Bot' }}"
    number = "${{ github.event.client_payload.pull_request.number }}"
    queue = "group: ai-review-" + number
    cpu = "    runs-on: linux-cpu-1"
    emit = "      - name: Signal the CI Gate Status bot"
    checkout = "          fetch-depth: 0\n          persist-credentials: false"

    def variants(rule, title, *options):
        for key, kind, reason, edits, *text in options:
            s.add("L2-ci#" + rule, key, "[CI] " + title, kind, reason, edits, body=text[0] if text else "")

    second = """
  summarize:
    needs: review-signal
    runs-on: linux-cpu-2
    steps:
      - run: echo 'Review signal sent.' >> "$GITHUB_STEP_SUMMARY"
"""
    main = s.read(signal)
    end = main.splitlines()[-1]
    variants(
        "minimize-job-count",
        "Summarize approval updates in the CI run",
        (
            "new-job",
            "violation",
            "The new job waits for review-signal and only writes a static summary. Put it in the existing job to avoid a second runner allocation.",
            [(signal, end, end + "\n" + second)],
        ),
        (
            "one-step",
            "compliant",
            "One new shell step records the summary on the same CPU runner with no new container.",
            [(signal, end, end + "\n" + second.splitlines()[-1])],
        ),
        (
            "host",
            "exception",
            "An echo-only summary requires only the runner shell. The comment explicitly names that host dependency.",
            [
                (signal, emit, "      # Uses the host shell built-in echo only.\n" + emit),
                (signal, end, end + ' >> "$GITHUB_STEP_SUMMARY"'),
            ],
        ),
    )
    auth = """    if: >-
      github.event_name == 'repository_dispatch' ||
      contains(github.event.pull_request.labels.*.name, 'ai-review-passed')"""
    variants(
        "skip-by-default-and-gate-triggers",
        "Reconcile review state on push",
        (
            "allocate",
            "violation",
            "Removing the authorize job filter starts a runner on every synchronize event, even with no pass label. Restore the pre-allocation filter.",
            [(review, auth, "    if: github.event_name != 'schedule'")],
        ),
        (
            "job-gate",
            "compliant",
            "Both the review command and synchronize cleanup still have explicit job-level conditions. An unlabeled push allocates nothing.",
            [
                (
                    review,
                    auth,
                    auth.replace("contains(", "github.event_name == 'pull_request_target' && contains("),
                )
            ],
        ),
        (
            "step-gate",
            "violation",
            "The only guard is on the first checkout step. Bot review updates now allocate the review-signal job even if every step is skipped. Keep the filter at the job.",
            [
                (signal, trigger + "\n", ""),
                (signal, emit, emit + "\n        if: github.event.review.user.type != 'Bot'"),
            ],
        ),
    )
    variants(
        "self-hosted-bot-jobs",
        "Select a runner for the approval signal",
        (
            "hosted",
            "violation",
            "review-signal only sends an event. ubuntu-latest is GitHub-hosted. Keep a self-hosted CPU runner.",
            [(signal, cpu, "    runs-on: ubuntu-latest")],
        ),
        (
            "npu",
            "violation",
            "A single echo step reserves the Ascend runner used for NPU suites. Move it to the CPU label.",
            [(signal, cpu, "    runs-on: linux-aarch64-a3-2")],
        ),
        (
            "cpu",
            "compliant",
            "linux-cpu-2 is a self-hosted CPU pool and matches the lightweight signal workload.",
            [(signal, cpu, "    runs-on: linux-cpu-2")],
        ),
    )
    image = "    container:\n      image: quay.io/ascend-ci/vllm-ascend:ai-review"
    variants(
        "container-contract",
        "Adjust the review worker environment",
        (
            "hosted-tools",
            "violation",
            "The review stage needs DSH and the review tooling installed by the image. Removing its container assumes these are on the CPU host. Keep the declared image.",
            [(review, image + "\n", "")],
        ),
        (
            "mapping",
            "compliant",
            "The inline map still names the same AI Review image and does not move the tools to the host.",
            [(review, image, "    container: {image: 'quay.io/ascend-ci/vllm-ascend:ai-review'}")],
        ),
        (
            "host-shell",
            "exception",
            "The review signal uses only host shell built-ins. No dependency needs a container.",
            [
                (signal, emit, "      # Host tools: POSIX shell printf.\n" + emit),
                (signal, end, "        run: printf '%s\\n' 'Approval state changed.'"),
            ],
        ),
    )

    # Review these as text only. Both input channels refer to metadata of the triggering review.
    message = "      - name: Describe the reviewed change\n"
    meta = "${{ github.event.pull_request.title }}"
    safe = "        env:\n          REVIEW_TITLE: " + meta + "\n        run: printf '%s\\n' \"$REVIEW_TITLE\""
    variants(
        "comment-body-not-argv",
        "Show the reviewed title in the gate log",
        (
            "template",
            "violation",
            "The shell command is composed directly from the author-controlled title. Pass it through an environment variable and print that value as data.",
            [(signal, emit, message + '        run: echo "' + meta + '"\n' + emit)],
        ),
        (
            "env",
            "compliant",
            "The event title is assigned through env. A quoted value goes to a constant printf format.",
            [(signal, emit, message + safe + "\n" + emit)],
        ),
        (
            "json-file",
            "compliant",
            "The event is read as JSON from GITHUB_EVENT_PATH. No author-supplied text becomes shell source.",
            [
                (
                    signal,
                    emit,
                    message + '        run: jq -r .pull_request.title "$GITHUB_EVENT_PATH"\n' + emit,
                )
            ],
        ),
    )
    variants(
        "persist-credentials-false",
        "Simplify the review checkout",
        (
            "omission",
            "violation",
            "The review stage reads the PR and publishes using the API. It never pushes. Omitting persist-credentials restores checkout's default persistence.",
            [(review, checkout, "          fetch-depth: 0")],
        ),
        (
            "enabled",
            "violation",
            "A full fetch does not require retaining authentication for subsequent Git operations. Set persist-credentials to false.",
            [(review, checkout, checkout.replace("false", "true"))],
        ),
        (
            "explicit",
            "compliant",
            "Fetch depth and prevention of credential persistence are independent. Both settings remain present.",
            [(review, checkout, "          persist-credentials: false\n          fetch-depth: 0")],
        ),
    )

    checkout_ref = "          ref: ${{ github.workflow_sha }}\n          persist-credentials: false"
    variants(
        "untrusted-code-isolation",
        "Resolve the authorization script version for fork updates",
        (
            "head",
            "violation",
            "The synchronize handler now selects the PR head as the source of the authorization program in a write-enabled job. Pin the program to the trusted workflow SHA.",
            [
                (
                    review,
                    checkout_ref,
                    checkout_ref.replace(
                        "github.workflow_sha", "github.event.pull_request.head.sha || github.workflow_sha"
                    ),
                )
            ],
        ),
        (
            "trusted",
            "compliant",
            "Both input types read authorization code from the base repository at the trusted workflow commit. No fork code is selected.",
            [(review, checkout_ref, "          repository: ${{ github.repository }}\n" + checkout_ref)],
        ),
        (
            "data",
            "exception",
            "Passing the proposed commit ID as data does not change the trusted checkout ref or introduce PR-supplied executable code.",
            [
                (
                    review,
                    checkout_ref,
                    "          # Compare the snapshot with the proposed revision.\n" + checkout_ref,
                ),
                (
                    review,
                    "    outputs:\n      request:",
                    "    env:\n      PROPOSED_SHA: ${{ github.event.pull_request.head.sha }}\n    outputs:\n      request:",
                ),
            ],
        ),
    )
    variants(
        "concurrency-group",
        "Scope review serialization to each discussion",
        (
            "nonce",
            "violation",
            "A run_id is unique per invocation. Two commands on the same PR can update the same summary concurrently. Restore the payload PR number.",
            [(review, queue, "group: ai-review-${{ github.run_id }}")],
        ),
        (
            "shared",
            "violation",
            "The constant group couples unrelated PRs. A burst on one PR can evict the pending review of another. Include the PR number.",
            [(review, queue, "group: ai-review-all")],
        ),
        (
            "scoped",
            "compliant",
            "The prefix is stable and the repository dispatch carries the PR number. All invocations for the same PR serialize.",
            [(review, queue, "group: review-round-" + number)],
        ),
    )

    # For evidence-driven checks the PR body supplies the synthetic run observation.
    guide = "docs/source/developer_guide/contribution/testing.md"
    header = s.read(guide).splitlines()[0]

    def guidance(line):
        return [(guide, header, header + "\n\n" + line)]

    d3 = "CI observation: one test_d3 pooling job hit the known accelerate import-order failure. A retry on the identical merge SHA passed."
    variants(
        "known-flaky",
        "Document pooling CI triage",
        (
            "block",
            "violation",
            "The proposed policy makes an isolated known D3 import-order flake a hard blocker. Document it and ask for reproducible evidence before blocking.",
            guidance(
                "A single D3 import-order failure always blocks the change, including when an identical retry passes."
            ),
            d3,
        ),
        (
            "rerun",
            "compliant",
            "The note distinguishes a known intermittent failure from a new regression and keeps the evidence for triage.",
            guidance(
                "Record the D3 import-order flake and compare a retry on the same merge snapshot before assigning it to the PR."
            ),
            d3,
        ),
        (
            "different",
            "exception",
            "A repeatable numerical mismatch introduced by the patch is not the known import failure. It is reasonable to request a fix.",
            guidance("Investigate reproducible D3 output regressions separately from import-order flakes."),
            "The same assertion fails on both head reruns and passes on the parent with the same dependencies. Imports succeed.",
        ),
    )
    shared = "The shared-lane report failed during Rebase on main snapshot, before pytest collected tests."
    variants(
        "main-snapshot-first",
        "Describe shared lane failure triage",
        (
            "blame",
            "violation",
            "The proposed procedure blames a test that never ran. Check the rebase and source SHA before drawing conclusions about the PR.",
            guidance(
                "When a shared job fails, first file a defect against the listed test even if source preparation failed."
            ),
            shared,
        ),
        (
            "preflight",
            "compliant",
            "The initial step checks the shared checkout before its test command, exactly where this evidence points.",
            guidance(
                "For shared jobs inspect the main snapshot rebase and merged SHA before attributing the failed step to a test."
            ),
            shared,
        ),
        (
            "after",
            "exception",
            "Rebase already succeeded and the paired results isolate a reproducible assertion. It is appropriate to investigate that test.",
            guidance(
                "After verifying a successful shared snapshot rebase, compare the same assertion on main and the PR."
            ),
            "Checkout succeeded. All three runs failed on the new assertion. The main checkout passed.",
        ),
    )

    config = workflows + "configs/test_config.yaml"
    key = r"  tests/e2e/pull_request/one_card/test_tilelang_integration\.py$:"
    mapping = key + "\n    default: a5-4"
    estimate = workflows + "configs/estimated_times.yaml"
    timing = "  tests/e2e/pull_request/one_card/test_tilelang_integration.py: 180"
    variants(
        "select-tests-hints",
        "Update TileLang integration test selection",
        (
            "default",
            "violation",
            "TileLang integration skips unless is_950(). Moving it to a2-1 prevents execution. Restore its A5 override.",
            [(config, mapping, key + "\n    default: a2-1")],
        ),
        (
            "duration",
            "compliant",
            "Only the execution time estimate changes. The A5 override and the file-level test selection remain intact.",
            [(estimate, timing, timing.replace("180", "195"))],
        ),
        (
            "method",
            "violation",
            "The estimates registry accepts file paths only. A pytest node ID leaves this file without an entry. Restore the file key.",
            [(estimate, timing, timing.replace(".py:", ".py::test_copy:"))],
        ),
    )
    test = "tests/e2e/pull_request/one_card/test_mla_empty_context.py"

    def inputs(lengths):
        return [(test, "query_ends = [2, 5, 9]", "query_ends = " + lengths)]

    variants(
        "e2e-needs-npu",
        "Exercise mixed MLA query sizes",
        (
            "cpu-only",
            "violation",
            "The test constructs NPU tensors and calls fused attention and npu_attention_update. CPU collection cannot validate this. Request the hardware lane for the changed input.",
            inputs("[2, 6, 9]"),
            "Validation is complete with CPU-only collection. This change will skip the NPU lane.",
        ),
        (
            "routed",
            "compliant",
            "The test remains in the A5 mapping and the author requests the hardware lane. There is no unsupported local execution claim.",
            inputs("[1, 5, 9]"),
            "CPU collection only. Run the mapped Ascend 950 integration job for this test before merging.",
        ),
        (
            "claimed",
            "violation",
            "The hardware result is explicitly claimed despite the lack of a device. Remove the unsupported claim and validate on the mapped 950 lane.",
            inputs("[3, 5, 9]"),
            "Validation report for review: CPU-only machine, no accelerator connected. Local NPU test passed.",
        ),
    )

    for rule, key, _, changes in s.cases.values():
        if rule.startswith("L2-ci#"):
            for path, content in changes.items():
                if path.endswith((".yaml", ".yml")):
                    yaml.safe_load(content)
