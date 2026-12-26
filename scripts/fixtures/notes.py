"""Review release changes in context, with measurements taken from the pinned tree."""


def build(s):
    env = "vllm_ascend/envs.py"
    config = "vllm_ascend/ascend_config.py"
    fragment = "release_notes/fragments/{{PR}}.yaml"
    flag = (
        env,
        '"VERBOSE": lambda: _bool_env("VERBOSE", False)',
        '"VERBOSE": lambda: _bool_env("VERBOSE", True)',
    )
    mc2 = (config, "    enable_prefill_mc2: bool = False", "    enable_prefill_mc2: bool = True")
    verbose_text = "Builds now enable verbose compilation logs by default. Previously VERBOSE defaulted to 0. Set VERBOSE=0 to keep compact output."
    prefill_text = "Prefill now enables MC2 by default where supported. Previously it was off. Set enable_prefill_mc2 to false in --additional-config to retain the previous behavior."
    cleanup = (env, "raw = os.getenv(name)", "raw: str | None = os.getenv(name)")
    typo = (env, "The version of vllm is installed.", "The installed version of vLLM.")

    def note(category, text, dest=fragment):
        return (
            dest,
            None,
            f"pr: {{{{PR}}}}\nentries:\n  - category: {category}\n    text: >-\n      {text}\n",
        )

    def cases(slug, title, variants, body=""):
        for key, kind, rationale, edits in variants:
            s.add("L2-rn#" + slug, key, title, kind, rationale, edits, body=body)

    cases(
        "fragment-required",
        "[Feature] Adjust compiler output on clean installs",
        [
            (
                "omitted",
                "violation",
                "setup.py passes CMAKE_VERBOSE_MAKEFILE when VERBOSE is on. A changed default affects ordinary builds. Add a numbered config fragment.",
                [flag],
            ),
            (
                "included",
                "compliant",
                "The new config fragment documents the default change and VERBOSE=0 migration.",
                [flag, note("config", verbose_text)],
            ),
            (
                "wrong-pr",
                "violation",
                "The fragment belongs to 99999999, not this change. Use this PR's integer in the filename and header.",
                [
                    flag,
                    (
                        "release_notes/fragments/99999999.yaml",
                        None,
                        f"pr: 99999999\nentries:\n  - category: config\n    text: {verbose_text}\n",
                    ),
                ],
            ),
        ],
    )
    cases(
        "fragment-required",
        "[Doc] Correct the environment reference comment",
        [
            (
                "typo",
                "exception",
                "This is grammar in a source comment. It changes neither the wheel nor a deployment procedure.",
                [typo],
            )
        ],
    )
    cases(
        "no-fragment-for-internal",
        "[Refactor] Annotate the optional build flag value",
        [
            (
                "private",
                "violation",
                "The annotation leaves parsing and defaults intact. Remove the release entry for this private typing change.",
                [cleanup, note("other", "Annotated the return value of the internal environment lookup.")],
            ),
            (
                "annotation",
                "compliant",
                "The type annotation leaves values unchanged. A fragment is unnecessary.",
                [cleanup],
            ),
        ],
    )
    cases(
        "no-fragment-for-internal",
        "[Refactor] Adjust the default build logging policy",
        [
            (
                "observable",
                "exception",
                "Despite the refactor title, unset VERBOSE now enables CMake logging. Keep the migration note.",
                [flag, note("config", verbose_text.replace("Builds", "Source builds"))],
            )
        ],
    )

    # The original 28205 edits and the pending fragment are in the same upstream revision.
    previous = "release_notes/fragments/28205.yaml"
    tag = "    export IMAGE=quay.io/ascend/vllm-ascend:{{ vllm_ascend_version }}\n"
    revert = []
    for model in ("27B", "Flash-Next"):
        path = f"docs/source/tutorials/models/Qwen3.8-{model}.md"
        text = s.read(path)
        assert text.count(tag) == (1 if model == "27B" else 2)
        revert.append((path, text, text.replace(tag, tag.rstrip() + "-a2\n")))
    removal = (previous, s.read(previous), None)
    cases(
        "cancelled-pr-fragment",
        "[Revert] Restore the Qwen3.8 A2 deployment image tags",
        [
            (
                "stale",
                "violation",
                "The A2 tag override was fully reverted before shipping. Remove 28205.yaml, which still announces the cancelled change.",
                revert,
            ),
            (
                "removed",
                "compliant",
                "All three exports revert and the pending fragment disappears. There is no released behavior change to describe.",
                revert + [removal],
            ),
            (
                "revert-note",
                "violation",
                "No release occurred between the changes. Remove the new fragment that would announce a revert of an unshipped change.",
                revert
                + [
                    removal,
                    note("bugfix", "Restored the A2-specific image suffix in the Qwen3.8 tutorials."),
                ],
            ),
        ],
        "For this release the registry retains the -a2 tags. Undo the image naming change from upstream PR 28205 in both tutorials. No release has included that PR.",
    )

    cases(
        "user-language",
        "[Feature] Enable MC2 for prefill by default",
        [
            (
                "internal",
                "violation",
                "The text only describes a dataclass initializer. State the externally observable default, the key and the override.",
                [mc2, note("config", "Changed the initializer of AscendConfig in ascend_config.py.")],
            ),
            (
                "user",
                "compliant",
                "The note explains what happens to prefill when the setting is omitted and how to opt out.",
                [mc2, note("config", prefill_text)],
            ),
            (
                "spelling",
                "violation",
                "The public field is enable_prefill_mc2. The proposed key prefill_mc2_enabled does not exist. Use the exact option name.",
                [mc2, note("config", prefill_text.replace("enable_prefill_mc2", "prefill_mc2_enabled"))],
            ),
        ],
    )

    perf = "release_notes/fragments/26451.yaml"
    old = s.read(perf)
    first = old.split("    text:")[0] + "    text: >-\n      "
    result = "STAIR EPLB rebalance planning drops from 12.1 s to 1.2 s"
    scenario = "on 4-card Ascend A3 serving Qwen3-30B-A3B-W8A8 (TP4/EP4, 8 redundant experts)"
    cases(
        "perf-scenario",
        "[Doc] Condense the STAIR performance entry",
        [
            (
                "metric",
                "violation",
                "The base records 12.1 s to 1.2 s. The revision drops the measured impact despite retaining the workload. Restore the backed comparison.",
                [(perf, old, first + "STAIR EPLB rebalance planning is faster " + scenario + ".\n")],
            ),
            (
                "scenario",
                "violation",
                "The times have no hardware or workload context. Retain the Ascend A3 topology and Qwen workload from the base.",
                [(perf, old, first + result + ".\n")],
            ),
            (
                "both",
                "compliant",
                "The pinned original measurement and the 4-card A3, Qwen and redundancy settings are all preserved.",
                [(perf, old, first + result + " " + scenario + ".\n")],
            ),
        ],
        "Retain the benchmark from the existing fragment while shortening the description.",
    )
    cases(
        "breaking-migration",
        "[Feature] Show compiler diagnostics by default",
        [
            (
                "step",
                "violation",
                "The new default is described without the opt-out step. Add VERBOSE=0 to preserve quiet builds.",
                [
                    flag,
                    note(
                        "config", "Compilation logs are now verbose by default. Previously logging was quiet."
                    ),
                ],
            ),
            (
                "meaning",
                "violation",
                "The setting is named but the old and new behavior of unset VERBOSE are missing. Explain what changes on upgrade.",
                [flag, note("config", "Use VERBOSE=0 for quieter compilation logs.")],
            ),
            (
                "complete",
                "compliant",
                "The prior and new default, the exact override and behavior without migration are present.",
                [
                    flag,
                    note(
                        "config",
                        "VERBOSE now defaults to 1 instead of 0, so builds print compiler diagnostics unless you set VERBOSE=0.",
                    ),
                ],
            ),
        ],
    )

    bug = "release_notes/fragments/27245.yaml"
    old_text = s.read(bug).split("    text: ")[1].rstrip()
    cases(
        "bugfix-symptom",
        "[Doc] Edit the sliding window release note",
        [
            (
                "implementation",
                "violation",
                "Users learn nothing about wrong attention output or the causal sliding-window trigger. State both instead of describing pre_tokens arithmetic.",
                [(bug, old_text, "Decremented pre_tokens before dispatching the FIA operator.")],
            ),
            (
                "context",
                "violation",
                "The new wording could apply to every attention backend. Name causal sliding-window FIA and the affected phases.",
                [(bug, old_text, "Fixed incorrect attention outputs.")],
            ),
            (
                "observable",
                "compliant",
                "The entry preserves the symptom, backend, sliding-window condition and affected stages.",
                [
                    (
                        bug,
                        old_text,
                        "Fixed wrong attention results during prefill and decode with causal sliding-window FIA.",
                    )
                ],
            ),
        ],
    )
    valid = note("config", verbose_text.replace("by default", "by default when VERBOSE is unset"))
    cases(
        "yaml-format",
        "[Feature] Update compilation output defaults",
        [
            (
                "category",
                "violation",
                "The release template has no settings category. Use the config category for a default change.",
                [flag, (fragment, None, valid[2].replace("category: config", "category: settings"))],
            ),
            (
                "required",
                "violation",
                "The entry field description is not text. The aggregator cannot consume this entry. Use the required text key.",
                [flag, (fragment, None, valid[2].replace("    text:", "    description:"))],
            ),
            (
                "sequence",
                "violation",
                "entries is a mapping rather than a sequence, so consumers iterating records get field names. Wrap the entry in a list.",
                [flag, (fragment, None, valid[2].replace("  - category", "    category"))],
            ),
            (
                "block",
                "compliant",
                "Integer PR number, list of entries, supported category and nonempty folded text all follow the template.",
                [flag, valid],
            ),
        ],
    )
