"""Configuration PRs spanning declaration, consumption, docs and validation."""

CONFIG = "vllm_ascend/ascend_config.py"
ENV = "vllm_ascend/envs.py"
TEST_ENV = "tests/ut/config/test_envs.py"
ENV_GUIDE = "docs/source/user_guide/configuration/env_vars.md"
CONFIG_GUIDE = "docs/source/user_guide/configuration/additional_config.md"
SCHED = "vllm_ascend/core/batch_job_aware_scheduler.py"
JOB_ANCHOR = "| `max_jobs` | int | `20` | Maximum number of tracked jobs. `0` means unlimited. |"


def release(text):
    return (
        "release_notes/fragments/{{PR}}.yaml",
        None,
        "pr: {{PR}}\nentries:\n  - category: config\n    text: >-\n      " + text + "\n",
    )


def build(s):
    env = "L2-external-interface#no-new-env-vars"
    marker = '    "VERBOSE": lambda: _bool_env("VERBOSE", False),'
    defaults = 'expected_defaults = {"COMPILE_CUSTOM_KERNELS": True, "VERBOSE": False}'

    def env_flag(key, default, comment):
        return [
            (ENV, marker, marker + f'\n    # {comment}\n    "{key}": lambda: _bool_env("{key}", {default}),'),
            (TEST_ENV, defaults, defaults[:-1] + f', "{key}": {default}' + "}"),
        ]

    key = "VLLM_ASCEND_CPU_BINDING"
    s.add(
        env,
        "runtime-default",
        "[Feature] Allow launchers to set the default CPU binding policy",
        "violation",
        "The new centralized key controls a runtime choice already exposed as "
        "AscendConfig.enable_cpu_binding. The worker reads it after configuration exists. Keep "
        "the typed boolean and pass the deployment policy through additional_config.",
        env_flag(key, True, "CPU binding default. Non-sensitive, 0 or 1, defaults to 1.")
        + [
            (
                CONFIG,
                "from vllm_ascend.config_utils import config",
                "from vllm_ascend import envs\nfrom vllm_ascend.config_utils import config",
            ),
            (
                CONFIG,
                "enable_cpu_binding: bool = True",
                "enable_cpu_binding: bool = dataclasses.field(default_factory=lambda: envs.VLLM_ASCEND_CPU_BINDING)",
            ),
            (
                ENV_GUIDE,
                "**Note:** Some environment",
                "`VLLM_ASCEND_CPU_BINDING` sets the default for "
                "`enable_cpu_binding`. Use `0` or `1` (default). This value is non-sensitive.\n\n**Note:** Some environment",
            ),
            release(
                "CPU binding previously defaulted to enabled. Set VLLM_ASCEND_CPU_BINDING=0 to change "
                "the default for workers without an explicit enable_cpu_binding value. Unset it to keep the old behavior."
            ),
        ],
        body="Our deployment scripts already use environment variables for build defaults.",
    )
    export = "VLLM_ASCEND_EXPORT_COMPILE_COMMANDS"
    switches = env_flag(
        export, True, "Export the build database. Non-sensitive, accepts 0 or 1, defaults to 1."
    ) + [
        (
            "setup.py",
            'cmake_args += ["-DCMAKE_EXPORT_COMPILE_COMMANDS=1"]',
            'cmake_args += [f"-DCMAKE_EXPORT_COMPILE_COMMANDS={int(envs.VLLM_ASCEND_EXPORT_COMPILE_COMMANDS)}"]',
        ),
    ]
    bootstrap = (
        "The wheel builder invokes CMake from setup.py before any engine or VllmConfig exists. "
        "Packagers need to omit compilation databases in distribution builds."
    )
    s.add(
        env,
        "build-doc-gap",
        "[Feature] Let wheel builders control compilation database export",
        "violation",
        "This is a legitimate pre-config consumer but neither the dict nor the generated "
        "environment reference says whether the new switch is sensitive. The bootstrap exception "
        "requires explicit sensitivity along with default, range, explanation and guide coverage.",
        [(path, old, new.replace("Non-sensitive, accepts", "Accepts")) for path, old, new in switches],
        body=bootstrap,
    )
    s.add(
        env,
        "wheel-build",
        "[Feature] Let wheel builders control compilation database export",
        "exception",
        "setup.py consumes this build-only key before VllmConfig can exist. The PR explains why, "
        "keeps parsing centralized and documents 0/1, the unchanged default and non-sensitive status "
        "both beside the definition and in the environment guide.",
        switches
        + [
            (
                ENV_GUIDE,
                "**Note:** Some environment",
                "During wheel builds, set `VLLM_ASCEND_EXPORT_COMPILE_COMMANDS=0` to skip the CMake "
                "compilation database. The default `1` enables export. Only `0` and `1` are valid. "
                "The value is non-sensitive.\n\n**Note:** Some environment",
            )
        ],
        body=bootstrap,
    )
    s.add(
        env,
        "upstream-build-limit",
        "[Feature] Respect the CMake parallel build setting when MAX_JOBS is absent",
        "exception",
        "CMAKE_BUILD_PARALLEL_LEVEL belongs to CMake. The existing MAX_JOBS handler "
        "reads a tool-owned setting without registering a new Ascend variable. MAX_JOBS still wins.",
        [
            (
                ENV,
                'os.getenv("MAX_JOBS", None)',
                'os.getenv("MAX_JOBS", os.getenv("CMAKE_BUILD_PARALLEL_LEVEL") or None)',
            ),
            (
                ENV,
                "If not set, the default value is None, which\n    # means all number of CPU cores will be used.",
                "When unset, follow CMAKE_BUILD_PARALLEL_LEVEL\n    # before using all available CPU cores.",
            ),
        ],
    )
    s.add(
        env,
        "existing-flag",
        "[Refactor] Use a single lookup for boolean build flags",
        "compliant",
        "Only the existing parser changes. VERBOSE and COMPILE_CUSTOM_KERNELS keep the "
        "same names, blank-value defaults and strict 0/1 behavior. The key set is unchanged.",
        [
            (
                ENV,
                'if value == "1":\n        return True\n    if value == "0":\n        return False',
                'if value in ("0", "1"):\n        return value == "1"',
            )
        ],
    )

    derive = "L2-external-interface#config-derive-automatically"
    shared = "        self.enable_shared_expert_dp = (\n            self.enable_shared_expert_dp"
    tp = "            and vc.parallel_config.tensor_parallel_size > 1\n        )\n        # FlashComm"
    field = "    enable_shared_expert_dp: bool = False"
    row = "| `enable_shared_expert_dp`"
    s.add(
        derive,
        "duplicate-topology",
        "[Feature] Check the shared expert TP degree during configuration",
        "violation",
        "The new shared_expert_tp_degree can only equal parallel_config.tensor_parallel_size. "
        "The startup comparison proves there is no independent choice. Remove the user field and use "
        "the already resolved TP size for the shared expert gate.",
        [
            (CONFIG, field, field + "\n    shared_expert_tp_degree: int | None = None"),
            (
                CONFIG,
                shared,
                """        degree = self.shared_expert_tp_degree
        if degree is not None and degree != vc.parallel_config.tensor_parallel_size:
            raise ValueError("shared_expert_tp_degree must match tensor_parallel_size")
        degree = vc.parallel_config.tensor_parallel_size if degree is None else degree
"""
                + shared,
            ),
            (CONFIG, tp, "            and degree > 1\n        )\n        # FlashComm"),
            (
                CONFIG_GUIDE,
                row,
                "| `shared_expert_tp_degree` | int or null | `null` | When set at startup, "
                "must match the tensor-parallel degree. The default follows TP. |\n" + row,
            ),
            release(
                "You can now set shared_expert_tp_degree to verify the tensor-parallel degree at startup. "
                "Leave it unset to keep using the engine's TP setting."
            ),
        ],
    )
    s.add(
        derive,
        "resolved-topology",
        "[Refactor] Derive shared expert eligibility from the parallel layout",
        "compliant",
        "The existing opt-in remains user policy. Both the EP capability and TP degree "
        "come from the resolved parallel config. No additional topology input is exposed.",
        [
            (
                CONFIG,
                shared + "\n            and vc.parallel_config.enable_expert_parallel\n" + tp,
                """        parallel = vc.parallel_config
        can_shard = parallel.enable_expert_parallel and parallel.tensor_parallel_size > 1
        self.enable_shared_expert_dp = self.enable_shared_expert_dp and can_shard
        # FlashComm""",
            )
        ],
    )
    s.add(
        derive,
        "duplicate-chip",
        "[Feature] Validate the accelerator family used for quantized communication",
        "violation",
        "The boolean must exactly match is_950(), already used by the quant_dtype "
        "default factory and preconditions. This exposes a redundant hardware fact to operators. "
        "Query is_950() directly and drop the extra input.",
        [
            (
                CONFIG,
                "    min_numel: int | None = None",
                "    min_numel: int | None = None\n    is_a5: bool = dataclasses.field(default_factory=is_950)",
            ),
            (
                CONFIG,
                '        if self.quant_dtype == "int8" and self.min_numel is None and is_950():',
                """        if self.is_a5 != is_950():
            raise ValueError("is_a5 must match the detected hardware")
        if self.quant_dtype == "int8" and self.min_numel is None and self.is_a5:""",
            ),
            (
                CONFIG_GUIDE,
                '| `quant_dtype` | `"int8"`',
                "| `is_a5` | Boolean, defaults to the detected A5 flag | "
                'When quantized all-reduce is enabled, this must match the detected chip family. |\n| `quant_dtype` | `"int8"`',
            ),
            release(
                "Quantized all-reduce can now verify is_a5 against the detected chip family. "
                "Omit is_a5 to keep automatic detection."
            ),
        ],
    )

    docs = "L2-external-interface#config-documentation"
    fields = [
        (
            CONFIG,
            "    max_jobs: int = 20",
            "    max_jobs: int = 20\n    cold_start_tokens: int = Field(default=128, gt=0)",
        ),
        (
            CONFIG,
            '                    "max_jobs": 20,',
            '                    "max_jobs": 20,\n                    "cold_start_tokens": 128,',
        ),
        (SCHED, "return self._COLD_START_DEFAULT_DECODE", "return self._config.cold_start_tokens"),
        (
            SCHED,
            "    # Fallback predicted decode length when no samples exist.\n    _COLD_START_DEFAULT_DECODE: int = 128\n",
            "",
        ),
        (
            "tests/ut/core/test_batch_job_aware_scheduler.py",
            "JobDecodeEstimator._COLD_START_DEFAULT_DECODE",
            "self.config.cold_start_tokens",
        ),
        release(
            "The batch scheduler now accepts scheduler_config.batch_job_sched_config.cold_start_tokens for jobs "
            "without decode history. Omit the setting to retain the previous 128-token estimate."
        ),
    ]
    policy = (
        "Operators know the typical output length of their offline jobs before the first request finishes. "
        "The existing threshold classifies predictions but does not specify the initial estimate."
    )
    full = (
        "| `cold_start_tokens` | int | `128` | Positive integer. With batch-job scheduling enabled, "
        "sets the decode estimate until the first sample for a job. Omit it to keep the previous fixed estimate. |"
    )
    title = "[Feature] Configure the initial decode estimate for offline jobs"
    s.add(
        derive,
        "deployment-policy",
        title,
        "exception",
        "This value describes the operator's expected "
        "output length for an unseen job. Model size, chip family and the classification threshold cannot "
        "supply it. The validated typed key preserves the original estimate when omitted.",
        fields + [(CONFIG_GUIDE, JOB_ANCHOR, JOB_ANCHOR + "\n" + full)],
        body=policy,
    )
    s.add(
        docs,
        "missing-table",
        title,
        "violation",
        "The estimator now reads a new public nested key. "
        "The dataclass example and release fragment do not replace the additional_config.md table. Add "
        "cold_start_tokens under scheduler_config.batch_job_sched_config with its type, default, positive "
        "range and first-sample behavior.",
        fields,
        body=policy,
    )
    s.add(
        docs,
        "incomplete-table",
        title,
        "violation",
        "The row names the integer and default but omits "
        "the positive range enforced by Field(gt=0) and when the estimate stops applying. Document the "
        "enabled batch scheduler and first recorded sample boundary.",
        fields
        + [
            (
                CONFIG_GUIDE,
                JOB_ANCHOR,
                JOB_ANCHOR + "\n| `cold_start_tokens` | int | `128` | Decode prediction. |",
            )
        ],
        body=policy,
    )
    s.add(
        docs,
        "documented-policy",
        title,
        "compliant",
        "The row sits under the correct nested heading, "
        "matches the integer's positive range and default, and explains first-sample behavior and how "
        "to retain the old estimate. The release entry agrees.",
        fields + [(CONFIG_GUIDE, JOB_ANCHOR, full + "\n" + JOB_ANCHOR)],
        body=policy,
    )
    updated = [
        (
            p,
            old,
            new.replace("default=128", "default=96").replace(
                '"cold_start_tokens": 128', '"cold_start_tokens": 96'
            ),
        )
        for p, old, new in fields[:-1]
    ]
    updated.append(
        release(
            "The initial offline decode estimate drops from 128 to 96 tokens. "
            "Set scheduler_config.batch_job_sched_config.cold_start_tokens to 128 to preserve "
            "the old behavior. Omit the key for the new estimate."
        )
    )
    s.add(
        docs,
        "changed-default",
        "[Feature] Tune the initial offline decode estimate",
        "violation",
        "Unconfigured jobs previously started at 128, but the new typed default is 96. "
        "The table lists the new value without a migration note. Explain the old and new defaults "
        "and how to restore 128 in additional_config.md as well as in the release entry.",
        updated
        + [
            (
                CONFIG_GUIDE,
                JOB_ANCHOR,
                JOB_ANCHOR + "\n| `cold_start_tokens` | int | `96` | "
                "Positive decode estimate for batch jobs until their first observation. |",
            )
        ],
        body=policy,
    )
    s.add(
        docs,
        "internal-state",
        "[Refactor] Name the shared expert topology constraint",
        "exception",
        "The local variable exists only while deriving the config. Neither a dataclass "
        "field nor a new key enters the public schema, so there is no documentation obligation.",
        [
            (CONFIG, shared, "        multi_rank = vc.parallel_config.tensor_parallel_size > 1\n" + shared),
            (CONFIG, tp, "            and multi_rank\n        )\n        # FlashComm"),
        ],
    )

    validate = "L2-external-interface#config-startup-validation"
    quantum = [
        (
            SCHED,
            """        return min(
            predict_blocks + self._config.reserve_margin_blocks,
            self._config.reserve_max_blocks,
        )""",
            """        quantum = self._config.reserve_quantum
        requested = predict_blocks + self._config.reserve_margin_blocks
        return min(_cdiv(requested, quantum) * quantum, self._config.reserve_max_blocks)""",
        ),
        (
            CONFIG_GUIDE,
            JOB_ANCHOR,
            JOB_ANCHOR + "\n| `reserve_quantum` | int | `1` | Positive block count. "
            "Round the batch scheduler's reserve up to this multiple before applying the cap. Omit to keep block precision. |",
        ),
        release(
            "You can now round the batch scheduler's KV reserve with scheduler_config.batch_job_sched_config.reserve_quantum. "
            "Leave it at 1 to retain single-block precision."
        ),
    ]
    quantum_field = "    reserve_margin_blocks: int = 2"
    title = "[Feature] Round the offline scheduler reserve in configurable block groups"
    qbody = "Some users prefer coarser reserve increments than the fixed additive margin. A quantum of one preserves existing admission."
    s.add(
        validate,
        "zero-quantum",
        title,
        "violation",
        "The int annotation accepts zero. With batch scheduling "
        "enabled and running requests, RunningBlockReserver._finalize_reserve calls _cdiv(requested, 0) and "
        "fails during admission. Enforce a strictly positive reserve_quantum in BatchJobSchedConfig.",
        [(CONFIG, quantum_field, quantum_field + "\n    reserve_quantum: int = 1")] + quantum,
        body=qbody,
    )
    s.add(
        validate,
        "positive-quantum",
        title,
        "compliant",
        "SchedulerConfig constructs the nested pydantic "
        "config at startup. Field(gt=0) rejects zero and negatives before the reserve calculation ever "
        "reaches _cdiv. The default is a valid one-block group.",
        [(CONFIG, quantum_field, quantum_field + "\n    reserve_quantum: int = Field(default=1, gt=0)")]
        + quantum,
        body=qbody,
    )

    # A lower bound specified in bytes is resolved before the existing A5 INT8 precondition.
    gate = '        if self.quant_dtype == "int8" and self.min_numel is None and is_950():'
    option = [
        (
            CONFIG,
            "    min_numel: int | None = None",
            "    min_numel: int | None = None\n    min_payload_mib: int | None = Field(default=None, gt=0)",
        ),
        (
            CONFIG_GUIDE,
            "| `min_numel` | Positive integer",
            "| `min_payload_mib` | Positive integer or null, default `null` | For enabled quantized all-reduce, "
            "specify the BF16 threshold in MiB. Mutually exclusive with `min_numel`. Omit for existing behavior. |\n"
            "| `min_numel` | Positive integer",
        ),
        release(
            "You can now set quantized_all_reduce_config.min_payload_mib instead of min_numel. "
            "Choose one threshold or omit the new key to retain the existing element-based setting."
        ),
    ]
    resolution = """        if self.min_payload_mib is not None:
            # Convert the BF16 payload from MiB to two-byte elements.
            self.min_numel = self.min_payload_mib * (1024 ** 2) // 2
"""
    title = "[Feature] Accept the quantized collective threshold in MiB"
    s.add(
        validate,
        "conflicting-gates",
        title,
        "violation",
        "The documented mutually exclusive settings "
        "min_numel and min_payload_mib are accepted together. The latter silently overwrites the former, "
        "so the communicator routes payloads using a different threshold. Reject the combination before "
        "resolving the MiB value.",
        option + [(CONFIG, gate, resolution + gate)],
    )
    s.add(
        validate,
        "exclusive-gates",
        title,
        "compliant",
        "The existing startup precondition now rejects "
        "a conflicting pair for enabled collectives before converting MiB to BF16 elements. Explicit "
        "thresholds participate in the existing A5 INT8 validation.",
        option
        + [
            (
                CONFIG,
                gate,
                """        if self.min_payload_mib is not None and self.min_numel is not None:
            raise ValueError("Set only one of min_payload_mib and min_numel")
"""
                + resolution
                + gate,
            )
        ],
    )
