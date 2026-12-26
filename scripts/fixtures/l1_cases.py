"""Small review PRs for coding, architectural and contribution guidelines."""

from .l0_cases import ENVS, REDUCE, SCHED, STATE, TEST_SCHED, UTILS

TEST_UTILS = "tests/ut/core/test_utils.py"
CONFIG = "vllm_ascend/ascend_config.py"
RUNNER = "vllm_ascend/worker/v2/model_runner.py"
SAMPLE = "vllm_ascend/worker/v2/sample/apply_top_k_top_p.py"
MODELS = "vllm_ascend/models/__init__.py"
PLUGIN = "vllm_ascend/__init__.py"
PATCH = "vllm_ascend/patch/platform/"
BUFFER = "vllm_ascend/worker/v2/input_batch.py"


def build(s):
    def add(rule, key, title, kind, rationale, edits, **meta):
        s.add("L1#" + rule, key, title, kind, rationale, edits, **meta)

    def pair(rule, title, before, bad, good, *, path, body=""):
        for kind, (key, after, reason) in (("violation", bad), ("compliant", good)):
            add(rule, key, title, kind, reason, [(path, before, after)], body=body)

    _style(add, pair)
    _execution(add, pair)
    _architecture(s, add, pair)
    _contribution(s, add, pair)


def _style(add, pair):
    imports = "top-level-imports"
    ceiling = "    return -(a // -b)"
    local = "    from vllm.utils.math_utils import cdiv\n\n    return cdiv(a, b)"
    add(
        imports,
        "local-math",
        "[Refactor] Use the shared ceiling division helper for block reserves",
        "violation",
        "The local cdiv import runs in an ordinary scheduler arithmetic helper. "
        "ascend_config already imports this utility at module scope and is a dependency here. "
        "No cycle or process isolation is involved. Move the import to the header.",
        [(SCHED, ceiling, local)],
    )
    add(
        imports,
        "module-math",
        "[Refactor] Use the shared ceiling division helper for block reserves",
        "compliant",
        "The upstream helper is imported alongside the scheduler dependencies. "
        "The wrapper keeps the existing local call and test surface.",
        [
            (SCHED, "import regex as re", "import regex as re\nfrom vllm.utils.math_utils import cdiv"),
            (SCHED, ceiling, "    return cdiv(a, b)"),
        ],
    )
    add(
        imports,
        "typing-only",
        "[Refactor] Annotate model configuration for KV transfer dispatch",
        "exception",
        "The quoted annotation needs VllmConfig only for static checking. TYPE_CHECKING "
        "keeps platform discovery free from an eager import of the vLLM config graph.",
        [
            (
                MODELS,
                "from importlib import import_module",
                "from importlib import import_module\nfrom typing import TYPE_CHECKING\n\nif TYPE_CHECKING:\n    from vllm.config import VllmConfig",
            ),
            (MODELS, "def configure_kv_transfer(config)", 'def configure_kv_transfer(config: "VllmConfig")'),
        ],
    )
    add(
        imports,
        "process-isolation",
        "[Refactor] Resolve the model registry only during plugin setup",
        "exception",
        "The package entry point is imported during early platform discovery. The local "
        "registry import remains lazy until the model plugin callback runs, so other processes "
        "avoid loading device adapters.",
        [
            (
                PLUGIN,
                "    from .models import register_model\n\n    register_model()",
                "    # Platform discovery runs in processes that never initialize the model registry.\n"
                "    from . import models\n\n    models.register_model()",
            )
        ],
    )

    globals_rule = "no-new-globals"
    cache = "        self._cache: dict[str, str] = {}"
    parser = "class JobNameParser:"
    add(
        globals_rule,
        "shared-cache",
        "[Refactor] Share parsed job labels across queue instances",
        "violation",
        "Every parser now aliases one mutable request cache. A parser's clear or remove "
        "affects all schedulers, and no lifetime or synchronization policy is given. Retain "
        "per-instance ownership or inject a deliberately shared cache.",
        [
            (SCHED, parser, "_JOB_NAMES: dict[str, str] = {}\n\n\n" + parser),
            (SCHED, cache, "        self._cache = _JOB_NAMES"),
        ],
    )
    add(
        globals_rule,
        "injected-cache",
        "[Refactor] Let job name parsers accept an existing request cache",
        "compliant",
        "An explicitly supplied mapping is owned by the caller. Existing parsers still "
        "create their own dictionaries, including when the injected cache would be empty.",
        [
            (
                SCHED,
                "def __init__(self) -> None:\n        self._pattern =",
                "def __init__(self, cache: dict[str, str] | None = None) -> None:\n        self._pattern =",
            ),
            (SCHED, cache, "        self._cache = {} if cache is None else cache"),
        ],
    )
    add(
        globals_rule,
        "immutable-label",
        "[Refactor] Name the scheduler's fallback job label",
        "exception",
        "The default job label is an immutable uppercase string. Request-specific data "
        "continues to live on each JobNameParser instance.",
        [
            (SCHED, parser, '_DEFAULT_JOB_NAME = "__default__"\n\n\n' + parser),
            (SCHED, 'm.group(1) if m else "__default__"', "m.group(1) if m else _DEFAULT_JOB_NAME"),
        ],
    )
    station = "_FALLBACK_COUNTS: dict[str, int] = {}"
    add(
        globals_rule,
        "diagnostic-counter",
        "[Misc] Record why quantized reductions use BF16",
        "violation",
        "The new module dictionary is written on every skipped collective, mixing "
        "communicators and relying on an unsynchronized read-modify-write. Uppercase spelling "
        "does not make the counter immutable. Store counts on the communicator or explain "
        "process lifetime and concurrency.",
        [
            (REDUCE, "class QuantizedAllReduce:", station + "\n\n\nclass QuantizedAllReduce:"),
            (
                REDUCE,
                "        if reason is not None:\n            if logger.isEnabledFor",
                "        if reason is not None:\n            _FALLBACK_COUNTS[reason] = _FALLBACK_COUNTS.get(reason, 0) + 1\n"
                "            if logger.isEnabledFor",
            ),
            (REDUCE, '"[QAR-SKIP] reason=%s group=%s', '"[QAR-SKIP] count=%d reason=%s group=%s'),
            (
                REDUCE,
                "                    reason,\n                    self.group_name,",
                "                    _FALLBACK_COUNTS[reason],\n                    reason,\n                    self.group_name,",
            ),
        ],
    )

    numbers = "no-magic-numbers"
    fallback = "return self._COLD_START_DEFAULT_DECODE"
    pair(
        numbers,
        "[Refactor] Centralize cold-start decode estimates",
        fallback,
        (
            "inline-guess",
            "return 128",
            "The literal in predict hides the cold-start policy and bypasses the existing named "
            "estimate. Use _COLD_START_DEFAULT_DECODE so the fallback and its documented policy stay aligned.",
        ),
        (
            "named-estimate",
            "return type(self)._COLD_START_DEFAULT_DECODE",
            "The estimate is read from the documented class constant. No unexplained policy number "
            "appears in the scheduling path.",
        ),
        path=SCHED,
    )
    add(
        numbers,
        "test-payload",
        "[Test] Cover a non-power-of-two ceiling division remainder",
        "exception",
        "The new values are concrete arithmetic test data in an existing case table. "
        "They express 97 tokens split across 12-token blocks, not a production threshold.",
        [
            (
                TEST_SCHED,
                '("single_block", 1, 16, 1),',
                '("single_block", 1, 16, 1),\n            ("uneven_blocks", 97, 12, 9),',
            )
        ],
    )
    add(
        numbers,
        "dimension-index",
        "[Refactor] Read the channel dimension from the trailing axis",
        "exception",
        "The new index selects a tensor dimension. The existing minimum channel "
        "threshold is unchanged, so it is outside the introduced-number check.",
        [(REDUCE, "input_.ndim < 2 or input_.shape[-1] < 64", "input_.ndim < 2 or input_.size(-1) < 64")],
    )

    sparse = """    if hf_text_config is None:
        return False
    if not include_kpool and model_uses_kpool_indexer(model_config):
        return False
    return (
        hasattr(hf_text_config, "index_topk")
        and not hasattr(hf_text_config, "compress_ratios")
        and not hasattr(hf_config, "compress_ratios")
    )"""
    merged = """    return (
        hf_text_config is not None
        and (include_kpool or not model_uses_kpool_indexer(model_config))
        and hasattr(hf_text_config, "index_topk")
        and not hasattr(hf_text_config, "compress_ratios")
        and not hasattr(hf_config, "compress_ratios")
    )"""
    paired = merged.replace(
        "        and (include_kpool",
        "        # A kpool indexer has its own cache layout unless the caller requests both.\n        and (include_kpool",
    ).replace(
        '        and hasattr(hf_text_config, "index_topk")',
        "        # The sparse indexer advertises its selection width on the text config.\n"
        '        and hasattr(hf_text_config, "index_topk")\n'
        "        # Compressed MLA uses a separate layout, declared on either the text or wrapper config.",
    )
    pair(
        "simplify-conditions",
        "[Refactor] Keep sparse indexer selection in one predicate",
        sparse,
        (
            "mixed-layouts",
            merged,
            "The combined predicate silently mixes kpool opt-in, the top-k "
            "marker and two distinct compression checks. Explain why kpool is gated and why either "
            "the text or wrapper compression field disqualifies the layout.",
        ),
        (
            "layout-reasons",
            paired,
            "The compound expression still has five terms. The new comments "
            "separately explain the kpool override, the sparse marker and both locations of the "
            "compression metadata. Further simplification is optional.",
        ),
        path=UTILS,
    )
    check = """    if connector == "AscendStoreConnector":
        if isinstance(backend, str) and backend.lower() == "memcache":
            return True"""
    nested = """    if connector == "AscendStoreConnector":
        if isinstance(backend, str):
            if backend.lower() == "memcache":
                return True"""
    pair(
        "simplify-conditions",
        "[Refactor] Separate the Memcache backend checks during connector traversal",
        check,
        (
            "nested-backend",
            nested,
            "This adds an undocumented nesting level for connector identity, "
            "backend type and case folding in shared connector traversal. Explain ownership of the "
            "backend field and why the string comparison must be guarded.",
        ),
        (
            "documented-backend",
            """    # Only AscendStore interprets backend as the store selection.
    if connector == "AscendStoreConnector":
        # Nested connector configs may supply non-string values that cannot be case-folded.
        if isinstance(backend, str):
            # Deployment files use both Memcache and memcache for the same backend.
            if backend.lower() == "memcache":
                return True""",
            "The comments cover the connector scope, the type requirement and "
            "the case-insensitive backend vocabulary. The nested structure itself is permitted.",
        ),
        path=UTILS,
    )

    language = "english"
    pair(
        language,
        "[Doc] Explain the missing build flag fallback",
        "    raw = os.getenv(name)",
        (
            "parser-comment",
            "    # 空字符串沿用默认值。\n    raw = os.getenv(name)",
            "A Chinese source comment was introduced in envs.py. Translate the explanation of blank "
            "exports into English. This is executable source outside the localization tree.",
        ),
        (
            "english-comment",
            "    # Shell templates may export an empty value for an unset build flag.\n    raw = os.getenv(name)",
            "The new source comment explains the blank-export case in English.",
        ),
        path=ENVS,
    )
    add(
        language,
        "test-docstring",
        "[Test] Describe cached job name behavior",
        "violation",
        "The new method docstring is Chinese text in tests/ut. Test prose has the same language "
        "requirement as code comments. Translate the cache expectation into English.",
        [
            (
                TEST_SCHED,
                "    def test_parse_caches_result(self):",
                '    def test_parse_caches_result(self):\n        """重复解析同一请求时复用缓存。"""',
            )
        ],
    )
    add(
        language,
        "english-guide",
        "[Doc] Explain whitespace in build flags",
        "violation",
        "The default env_vars.md is an English page. Translate the newly inserted Chinese "
        "explanation of whitespace around numeric flags or place a translation in the locale tree.",
        [
            (
                "docs/source/user_guide/configuration/env_vars.md",
                "**Note:** Some environment",
                "`VERBOSE` 和 `COMPILE_CUSTOM_KERNELS` 会忽略数值两侧的空格。\n\n**Note:** Some environment",
            )
        ],
    )
    add(
        language,
        "translated-readme",
        "[Doc] Clarify the Chinese getting started heading",
        "exception",
        "README.zh.md is the official localized README. Chinese headings in this file are explicitly allowed.",
        [("README.zh.md", "## 开始使用", "## 开始使用 vLLM Ascend")],
    )
    add(
        language,
        "paired-template",
        "[Doc] Clarify navigation guidance for Chinese tutorial authors",
        "exception",
        "template-supplement.zh.md has an English sibling and is in the designated "
        "_templates directory. This is an official Chinese template.",
        [("docs/source/_templates/template-supplement.zh.md", "## 3 文档导航配置", "## 3 配置文档导航")],
    )

    why = "comment-why"
    gate = "    if _USE_NPU_TOP_K_TOP_P:\n        return _apply_top_k_top_p_npu(logits, k, p, has_topp_only_rows=has_topp_only_rows)"
    direct = """    if _USE_NPU_TOP_K_TOP_P:
        if k is None and p is None:
            return logits
        return _apply_top_k_top_p_npu(logits, k, p, has_topp_only_rows=has_topp_only_rows)"""
    for key, kind, reason, edit in (
        (
            "unexplained-sampling",
            "violation",
            "The dispatch code now handles absent k and p only on "
            "the fused operator branch. Explain why no filtering is required and why this avoids invoking "
            "that operator. This is a permanent dispatch contract, with no temporary compatibility claim.",
            direct,
        ),
        (
            "sampling-contract",
            "compliant",
            "The inline explanation names both missing filter inputs "
            "and the identity operation they imply for fused dispatch. A temporary workaround is not introduced.",
            direct.replace(
                "        if k",
                "        # With neither cutoff set, filtering is an identity and needs no fused operator call.\n        if k",
            ),
        ),
    ):
        add(
            why,
            key,
            "[Refactor] Handle unfiltered batches at the NPU sampler dispatch point",
            kind,
            reason,
            [
                (SAMPLE, gate, edit),
                (
                    SAMPLE,
                    "    if k is None and p is None:\n        return logits\n    return torch_npu.npu_top_k_top_p",
                    "    return torch_npu.npu_top_k_top_p",
                ),
            ],
        )
    add(
        why,
        "ordinary-cache",
        "[Refactor] Use membership checks for parsed job names",
        "exception",
        "This is a plain in-memory dictionary cache hit. No model, chip, operator or upstream "
        "special case is introduced and the branch requires no architecture rationale.",
        [
            (
                SCHED,
                "job_name = self._cache.get(request_id)\n        if job_name is not None:\n            return job_name",
                "if request_id in self._cache:\n            return self._cache[request_id]",
            )
        ],
    )

    none = "no-silent-none"
    pair(
        none,
        "[Refactor] Handle requests without a decode estimate",
        "        if job_stat is None:\n            return self._COLD_START_DEFAULT_DECODE",
        (
            "missing-prediction",
            "        if job_stat is None:\n            return None",
            "A job with no completed requests has no statistic. _collect_job_decode_info compares "
            "the returned prediction with an integer threshold, so None raises TypeError. Return the "
            "cold-start estimate for this supported case.",
        ),
        (
            "cold-estimate",
            "        if job_stat is None:\n            estimate = self._COLD_START_DEFAULT_DECODE\n            return estimate",
            "The cold-start case still yields an integer to _collect_job_decode_info. The threshold "
            "comparison needs no caller-side fallback.",
        ),
        path=SCHED,
    )
    add(
        none,
        "invalid-flag",
        "[Refactor] Keep flag conversion errors out of build setup",
        "violation",
        "Invalid nonempty COMPILE_CUSTOM_KERNELS values now produce None. setup.py treats it as "
        "false and skips compilation, hiding a malformed request. Raise a named ValueError.",
        [
            (
                ENVS,
                """raise ValueError(f"Invalid value for environment variable {name}: {raw!r}. Expected '0' or '1'.")""",
                "return None  # Unrecognized flag",
            )
        ],
    )
    add(
        none,
        "absent-layer",
        "[Refactor] Separate non-layer prefixes from index parsing",
        "exception",
        "parse_layer_idx explicitly returns int or None. is_mtp_layer checks the missing-index "
        "case before comparing layer numbers. An absent prefix match is a normal lookup result.",
        [
            (
                UTILS,
                "return int(match.group(1)) if match else None",
                "if match is None:\n        return None\n    return int(match.group(1))",
            )
        ],
    )
    add(
        none,
        "no-pending-wave",
        "[Refactor] Handle an absent request queue before reading a sample stamp",
        "exception",
        "WaveTracker.take_sample_wave advertises an optional stamp. An absent queue "
        "means there is no pending sample, which callers can distinguish from a legitimate wave zero.",
        [
            (
                STATE,
                "            if not q:\n                return None\n            wave = q.popleft()",
                "            if q is None or len(q) == 0:\n                return None\n            wave = q.popleft()",
            )
        ],
    )


def _execution(add, pair):
    item = "no-item-sync"
    anchor = "        logits = logits[:num_logits]\n        if self.masked_token_ids is not None:"
    why = (
        "The LM-head TP runner owns the padded gather and unpadding before the sampler sees its rows. "
        "Diagnostics here cover the Ascend path only. Existing model outputs and the non-TP delegate are unchanged."
    )
    pair(
        item,
        "[Misc] Include LM-head batch statistics in debug logs",
        anchor,
        (
            "eager-debug",
            """        logits = logits[:num_logits]
        logger.debug("Sample rows=%d, nonfinite=%s", num_logits, (~torch.isfinite(logits)).any().item())
        if self.masked_token_ids is not None:""",
            "NPU logits are produced for every LM-head TP sample. Python evaluates any().item() before "
            "checking the debug level, imposing a host wait even in normal serving. Keep only host "
            "metadata in logs or defer the device check and supply profiling evidence.",
        ),
        (
            "host-shape",
            """        logits = logits[:num_logits]
        logger.debug("LM-head rows=%d, capacity=%d", num_logits, capacity)
        if self.masked_token_ids is not None:""",
            "num_logits is taken from tensor shape metadata and capacity is already a Python integer. "
            "Logging them never reads a device value.",
        ),
        path=RUNNER,
        body=why,
    )
    add(
        item,
        "mask-test",
        "[Refactor] Avoid rewriting logits when no positions were filtered",
        "violation",
        "On the non-default mask_value sampling path, masked is computed on the logits "
        "device. any().item() blocks each invocation to decide whether to launch torch.where. "
        "Keep the existing device-side selection or document and profile a necessary synchronization.",
        [
            (
                SAMPLE,
                "        out = torch.where(masked, mask_value, out)",
                "        if masked.any().item():\n            out = torch.where(masked, mask_value, out)",
            )
        ],
        body="Our sampler calls the registered top-p filter on NPU logits once per decode step with mask_value=-100.0. Avoid rewriting the output when no position was removed.",
    )
    add(
        item,
        "cpu-upper-bound",
        "[Misc] Trace the longest scheduled sequence before attention",
        "exception",
        "torch.from_numpy wraps the CPU upper-bound array built by np.add. The maximum "
        "and item() operate entirely on host memory. The similarly named live NPU seq_lens is untouched.",
        [
            (
                RUNNER,
                "        seq_lens_cpu_upper_bound = torch.from_numpy(seq_lens_cpu_upper_bound_np)",
                """        seq_lens_cpu_upper_bound = torch.from_numpy(seq_lens_cpu_upper_bound_np)
        if num_reqs and logger.isEnabledFor(logging.DEBUG):
            logger.debug("Longest scheduled sequence bound=%d", seq_lens_cpu_upper_bound[:num_reqs].max().item())""",
            )
        ],
        body="The runner computes the CPU upper bound before metadata reaches model hooks. "
        "Only debug mode scans host values and no model inputs or device operations change.",
    )

    transfers = "no-cpu-transfer-hot-path"
    mapping = "        num_computed_tokens_np = self.req_states.num_computed_tokens_np[idx_mapping_np]"
    pair(
        transfers,
        "[Refactor] Gather the computed token counts for the scheduled batch",
        mapping,
        (
            "mapping-roundtrip",
            "        num_computed_tokens_np = self.req_states.num_computed_tokens_np[idx_mapping.cpu().numpy()]",
            "idx_mapping was just copied from idx_mapping_np to self.device by async_copy_to_gpu. "
            "Copying it back blocks input preparation for every batch even though the host array "
            "is still in scope. Index with idx_mapping_np.",
        ),
        (
            "host-index",
            "        num_computed_tokens_np = np.take(self.req_states.num_computed_tokens_np, idx_mapping_np)",
            "Both the source counts and indices are host arrays. np.take preserves request order "
            "without accessing the freshly uploaded tensor.",
        ),
        path=RUNNER,
    )
    pair(
        transfers,
        "[Refactor] Populate the padding validity mask in a single assignment",
        "        mask[:num_tokens].fill_(False)\n        mask[num_tokens:].fill_(True)",
        (
            "host-mask",
            """        padding = torch.arange(num_tokens_after_padding, device="cpu") >= num_tokens
        mask.copy_(padding)""",
            "prepare_padding_mask writes the NPU input buffer on every padded step. The CPU arange "
            "and copy_ now transfer a full mask per step. Fill the destination slices in place or "
            "construct the mask on the same device.",
        ),
        (
            "device-fill",
            """        mask.fill_(True)
        mask[:num_tokens].zero_()""",
            "Both writes target the existing mask view. Live rows become false and padding stays true "
            "without any cross-device transfer, including when the entire batch is live.",
        ),
        path=RUNNER,
    )
    add(
        transfers,
        "numpy-view",
        "[Refactor] Make the host sequence buffer alias explicit",
        "exception",
        "AscendInputBuffers creates seq_lens_cpu with device='cpu'. Its NumPy view shares CPU "
        "storage. The explicit cpu() is an identity here, and initialization is outside the token loop.",
        [
            (
                BUFFER,
                "self.seq_lens_np: np.ndarray = self.seq_lens_cpu.numpy()",
                "self.seq_lens_np: np.ndarray = self.seq_lens_cpu.cpu().numpy()",
            )
        ],
    )

    rationale = "model-runner-justified"
    profile = "        with override_mrv2_in_profile_run(True):\n            if ("
    trace = '        logger.info_once("PCP startup budget %d tokens per rank", profile_tokens)\n'
    title = "[Misc] Report the rank-local PCP profiling budget at startup"
    add(
        rationale,
        "profile-ownership",
        title,
        "violation",
        "The new startup diagnostic runs inside "
        "NPUModelRunner.profile_run, but the PR gives no reason it belongs there, no cost on NPU "
        "and no model-compatibility analysis. Explain why only the runner sees the resolved budget "
        "and quantify the host-only, startup-only impact.",
        [(RUNNER, profile, trace + profile)],
        body="Include the computed token count in engine startup logs.",
    )
    add(
        rationale,
        "profile-body",
        title,
        "compliant",
        "The PR identifies where the final local budget "
        "is available, why model callbacks cannot observe it and the exact cost and compatibility "
        "scope. The added log reads only host integers during startup.",
        [
            (
                RUNNER,
                profile,
                '        logger.info_once("PCP profile tokens local=%d global=%d", profile_tokens, global_tokens)\n'
                + profile,
            )
        ],
        body="Model hooks run after the runner has substituted the local profile budget, so they cannot "
        "compare it to the original global budget. A single host log during profile_run adds no "
        "NPU operations or decode work and preserves every model's token allocation. The existing "
        "profile tests exercise the same budget calculation.",
    )
    log_mask = '        logger.debug("LM-head padding rows=%d", capacity - num_logits)\n'
    insert = "        sample_indices = lmhead_tp_pad_rows("
    add(
        rationale,
        "partial-impact",
        "[Misc] Trace extra LM-head sampling rows",
        "violation",
        "The PR explains the host-only cost but omits why sampler or model extension points cannot "
        "own this new runner behavior and which paths it affects. Explain the gather/trim boundary "
        "and compatibility with regular and speculative sampling.",
        [(RUNNER, insert, log_mask + insert)],
        body="The new diagnostic uses integer metadata and introduces no device wait.",
    )
    add(
        rationale,
        "inline-impact",
        "[Misc] Trace LM-head padding at the gather boundary",
        "compliant",
        "The inline rationale covers the extension boundary, host-only performance impact, and "
        "compatibility of TP, non-TP and draft sampling. A separate PR paragraph is optional.",
        [
            (
                RUNNER,
                insert,
                """        # Only this runner sees both sizes. The sampler sees trimmed rows and the model sees padded rows.
        # Host integer logging adds no NPU work. Both samplers keep their inputs, and non-TP returns above.
"""
                + log_mask
                + insert,
            )
        ],
    )
    add(
        rationale,
        "same-behavior",
        "[Refactor] Name the count of live LM-head logits",
        "exception",
        "Only a local alias changes. The same row count is read and the same prefix is returned "
        "to both samplers. The rule concerns new runner behavior.",
        [
            (
                RUNNER,
                "        num_logits = input_batch.logits_indices.shape[0]",
                "        live_rows = input_batch.logits_indices.shape[0]",
            ),
            (RUNNER, anchor, anchor.replace("num_logits", "live_rows")),
        ],
    )


def _architecture(s, add, pair):
    patch = "patch-justified"
    old = PATCH + "patch_kimi_k31_config.py"
    forwarding = "from vllm.model_executor.models.config import MODELS_CONFIG_MAP, VerifyAndUpdateConfig\n"
    start = s.read(old).index("# Keep native MXFP4")
    overrides = s.read(old)[start : s.read(old).index("class KimiK31TextConfig")]
    registration = "import vllm_ascend.patch.platform.patch_kimi_k31_config  # noqa"
    catalog = "vllm_ascend/patch/__init__.py"
    target = "#   2. `vllm.model_executor.models.config.MODELS_CONFIG_MAP` Kimi entries"
    future = (
        "#       Remove the override when upstream Kimi respects platform support\n"
        "#       for quantization, attention and cache defaults."
    )
    split = [
        (old, forwarding, ""),
        (old, overrides, ""),
        (PATCH + "patch_kimi_defaults.py", None, forwarding + "\n" + overrides.rstrip() + "\n"),
        (
            PATCH + "__init__.py",
            registration,
            "import vllm_ascend.patch.platform.patch_kimi_defaults  # noqa\n" + registration,
        ),
        (catalog, target, "#\n# ** File: platform/patch_kimi_defaults.py **\n" + target.replace("2.", "1.")),
    ]
    title = "[Refactor] Split Kimi checkpoint policy from schema registration"
    add(
        patch,
        "no-plan",
        title,
        "violation",
        "The new platform entry overrides the Kimi verifier map. "
        "It explains the upstream GPU defaults but replaces the removal criterion with local maintenance "
        "only. Specify how platform-aware verification will be contributed to vLLM and when to retire "
        "the override.",
        split + [(catalog, future, "#       Maintain the Kimi defaults in this platform module.")],
        body="Separating the model config policy lets us maintain the supported architectures independently.",
    )
    add(
        patch,
        "narrow-target",
        title,
        "compliant",
        "The override is relocated, with its three existing "
        "Kimi keys and no wider change. Both the catalog and PR identify MODELS_CONFIG_MAP, why a "
        "platform-aware verifier is needed and how the adapter can be retired.",
        split,
        body="Only the Kimi entries of vllm.model_executor.models.config.MODELS_CONFIG_MAP move. "
        "This remains a startup-only assignment. We will propose a platform capability check to the "
        "upstream Kimi verifier and delete the override when supported releases preserve NPU quantization and cache choices.",
    )
    add(
        patch,
        "broad-remap",
        title,
        "violation",
        "A Kimi-only default correction now replaces every "
        "existing architecture's verifier. Other model families lose their own validation. Keep the "
        "override limited to the three Kimi keys and leave unrelated upstream entries intact.",
        split
        + [
            (
                PATCH + "patch_kimi_defaults.py",
                "    MODELS_CONFIG_MAP[architecture] = VerifyAndUpdateConfig",
                "    MODELS_CONFIG_MAP[architecture] = VerifyAndUpdateConfig\n\n"
                "for architecture in tuple(MODELS_CONFIG_MAP):\n    MODELS_CONFIG_MAP[architecture] = VerifyAndUpdateConfig",
            )
        ],
        body="The upstream contribution will move platform selection into the Kimi verifier.",
    )
    add(
        patch,
        "existing-doc",
        "[Doc] Explain Kimi indexer cache selection in the platform adapter",
        "exception",
        "Only the docstring in an existing patch changes. No patch entry or upstream "
        "override is introduced, so the new-entry justification rule does not apply.",
        [
            (
                old,
                "FP8 attention KV transfers use SFA kernel blocks even when KDA needs larger manager blocks.",
                "Select SFA kernel blocks for FP8 transfer and defer other cache dtypes to the caller.",
            )
        ],
    )

    registry = "model-registry-pattern"
    mapping = """    ModelRegistry.register_model(
        "Gemma4ForConditionalGeneration",
        "vllm_ascend.models.gemma4_mm:AscendGemma4ForConditionalGeneration",
    )
"""
    entry = "    from .models import register_model\n\n    register_model()"
    add(
        registry,
        "plugin-side-effect",
        "[Refactor] Register the Gemma4 multimodal adapter at plugin startup",
        "violation",
        "The top-level plugin callback now owns Gemma4 registration outside models/__init__.py. "
        "Direct model registry setup no longer installs the adapter. Restore the lazy mapping in "
        "models.register_model and delegate to that single registry from the plugin.",
        [
            (MODELS, mapping, ""),
            (PLUGIN, entry, "    from vllm import ModelRegistry\n" + entry + "\n" + mapping.rstrip()),
        ],
    )
    add(
        registry,
        "registry-local",
        "[Refactor] Keep Gemma4 registration alongside other vision adapters",
        "compliant",
        "The mapping remains in models.register_model and still resolves the Ascend subclass "
        "of the upstream Gemma4 wrapper by string. No device model is imported eagerly.",
        [(MODELS, mapping, ""), (MODELS, "    # Ascend Qwen3.5-VL:", mapping + "    # Ascend Qwen3.5-VL:")],
    )
    legacy = """    ModelRegistry.register_model(
        "LlamaForCausalLMEagle3", "vllm_ascend.models.llama_eagle3:AscendEagle3LlamaForCausalLM"
    )
"""
    canonical = legacy.replace("LlamaForCausalLMEagle3", "Eagle3LlamaForCausalLM")
    add(
        registry,
        "alias-divergence",
        "[Refactor] Standardize Eagle3 Llama registration",
        "violation",
        "The release alias LlamaForCausalLMEagle3 now resolves the upstream base class directly, "
        "bypassing AscendEagle3LlamaForCausalLM.load_weights and its rotated embedding handling. "
        "Map both names to the existing Ascend subclass through the central registry.",
        [
            (
                MODELS,
                legacy,
                legacy.replace(
                    "vllm_ascend.models.llama_eagle3:AscendEagle3LlamaForCausalLM",
                    "vllm.model_executor.models.llama_eagle3:Eagle3LlamaForCausalLM",
                ),
            )
        ],
    )
    add(
        registry,
        "alias-pair",
        "[Refactor] Standardize Eagle3 Llama registration",
        "compliant",
        "The two real architecture names share a single lazy string to the existing Ascend subclass. "
        "Its constructor and checkpoint adaptation still extend the upstream implementation.",
        [
            (MODELS, legacy, ""),
            (
                MODELS,
                canonical,
                """    for architecture in ("Eagle3LlamaForCausalLM", "LlamaForCausalLMEagle3"):
        ModelRegistry.register_model(architecture, "vllm_ascend.models.llama_eagle3:AscendEagle3LlamaForCausalLM")
""",
            ),
        ],
    )

    sunset = "workaround-sunset"
    legacy_test = '    if vllm_version_is("0.35.0"):\n        return {}'
    skip = '    if vllm_version_is("0.35.0"):\n        # The release predates scheduler checkpoint metadata.\n        return {}'
    pair(
        sunset,
        "[Refactor] Document legacy scheduler handling for Mamba checkpoints",
        legacy_test,
        (
            "missing-todo",
            skip,
            "The changed compatibility branch drops the checkpoint fields on v0.35.0. "
            "It explains the missing API but provides no adjacent TODO or removal criterion. Track the "
            "empty-field fallback until the last release without checkpoint metadata is retired.",
        ),
        (
            "retire-release",
            """    # TODO: vLLM 0.35.0 lacks the checkpoint metadata API. Return no extra fields
    # on that release and remove this branch when support for 0.35.0 ends.
    if vllm_version_is("0.35.0"):
        return {}""",
            "The adjacent TODO states the missing API, release-specific empty mapping and "
            "concrete removal condition. An upstream link is unnecessary when none is known.",
        ),
        path=BUFFER,
    )
    add(
        sunset,
        "indefinite-retirement",
        "[Refactor] Track scheduler checkpoint compatibility",
        "violation",
        "The TODO asks for a revisit but never says which upstream capability is missing "
        "or when the empty result can be deleted. State that 0.35.0 lacks checkpoint fields and retire "
        "the fallback when that support window closes.",
        [(BUFFER, legacy_test, "    # TODO: Revisit this compatibility branch later.\n" + legacy_test)],
    )
    checkpoint = (
        "checkpoints = align_mamba_prefill_checkpoints(scheduler_output.mamba_prefill_checkpoints, req_ids)"
    )
    add(
        sunset,
        "split-compatibility",
        "[Refactor] Align Mamba scheduler metadata by request order",
        "violation",
        "The version-specific empty result is now duplicated for empty and nonempty batches. "
        "Identical TODOs cannot prevent divergence. Use a single version guard before alignment.",
        [
            (
                BUFFER,
                legacy_test,
                """    # TODO: Skip unavailable checkpoint metadata until vLLM 0.35.0 is retired.
    if not req_ids and vllm_version_is("0.35.0"):
        return {}""",
            ),
            (
                BUFFER,
                checkpoint,
                """# TODO: Skip unavailable checkpoint metadata until vLLM 0.35.0 is retired.
    if req_ids and vllm_version_is("0.35.0"):
        return {}
    """
                + checkpoint,
            ),
        ],
    )
    add(
        sunset,
        "permanent-optional",
        "[Refactor] Skip the optional custom operator library lookup early",
        "exception",
        "No vendor directory is an intentional build mode when custom kernels are disabled. "
        "The early return reflects a permanent optional component and is unrelated to release compatibility.",
        [
            (
                UTILS,
                "    if not os.path.exists(vendor_path):\n        return",
                "    # Builds without custom kernels have no vendor directory to register.\n"
                "    if not os.path.isdir(vendor_path):\n        return",
            )
        ],
    )

    reuse = "reuse-upstream"
    upstream = "from vllm.utils.math_utils import cdiv"
    add(
        reuse,
        "copied-cdiv",
        "[Refactor] Keep token alignment arithmetic in the config module",
        "violation",
        "The removed import identifies the exact vLLM cdiv implementation. Recreating "
        "the same positive ceiling division for batch alignment adds a second implementation with "
        "no incompatibility. Restore the upstream import.",
        [
            (CONFIG, upstream + "\n", ""),
            (
                CONFIG,
                "def _get_requested_moe_backend(",
                "def cdiv(tokens: int, degree: int) -> int:\n    return (tokens + degree - 1) // degree\n\n\n"
                "def _get_requested_moe_backend(",
            ),
        ],
    )
    add(
        reuse,
        "upstream-padding",
        "[Refactor] Reuse vLLM token alignment arithmetic",
        "compliant",
        "pad_num_tokens now uses the same upstream cdiv primitive as the config path. The existing "
        "shared-expert and SP guards still own the Ascend-specific policy.",
        [
            (
                UTILS,
                "from vllm.sequence import IntermediateTensors",
                "from vllm.sequence import IntermediateTensors\n" + upstream,
            ),
            (
                UTILS,
                "return (num_tokens + tp_size - 1) // tp_size * tp_size",
                "return cdiv(num_tokens, tp_size) * tp_size",
            ),
        ],
    )
    reference = "    return apply_top_k_top_p_pytorch(logits, k=k, p=p)"
    add(
        reuse,
        "split-reference",
        "[Refactor] Separate reference sampling for top-k and top-p",
        "violation",
        "Both branches dispatch the same upstream reference with exactly the same arguments. "
        "There is no distinct top-p policy here. Normalize to one call so the implementations "
        "cannot drift.",
        [(SAMPLE, reference, "    if k is None:\n    " + reference + "\n" + reference)],
    )
    add(
        reuse,
        "shared-reference",
        "[Refactor] Reuse the reference filtering adapter for custom mask values",
        "compliant",
        "The custom-value branch now calls the existing wrapper over the upstream "
        "reference implementation. Its local sentinel handling still preserves original infinities, "
        "and the wrapper remains available to the 310P CPU fixtures.",
        [
            (
                SAMPLE,
                "out = apply_top_k_top_p_pytorch(sanitized, k=k, p=p)",
                "out = _apply_top_k_top_p_pytorch(sanitized, k, p, has_topp_only_rows=has_topp_only_rows)",
            )
        ],
    )
    _shared_paths(add, pair)


def _shared_paths(add, pair):
    model = "no-model-branch"
    mamba = "vllm_ascend/worker/v2/model_states/mamba_hybrid.py"
    pcp = "        return model_uses_kpool_indexer(model_config) or model_uses_kimi_kda(model_config)"
    pair(
        model,
        "[Refactor] Select the global PCP view in hybrid model state",
        pcp,
        (
            "inline-family",
            """        text = model_config.hf_text_config
        if getattr(text, "model_type", None) in ("kimi_linear", "kimi_k31"):
            return bool(getattr(text, "linear_attn_config", None)) or model_uses_kpool_indexer(model_config)
        return model_uses_kpool_indexer(model_config)""",
            "The shared hybrid model state now knows two Kimi model_type names and the linear attention "
            "schema. The existing model_uses_kimi_kda helper already owns this decision. Delegate "
            "there so adding a new architecture does not require editing the common preparation path.",
        ),
        (
            "delegated-selection",
            """        # Both layouts build the attention metadata against the global PCP batch.
        if model_uses_kpool_indexer(model_config):
            return True
        return model_uses_kimi_kda(model_config)""",
            "PCP preparation continues to ask the existing layout helpers. No family strings or "
            "model classes leak into the shared builder.",
        ),
        path=mamba,
    )
    attention = "vllm_ascend/worker/v2/attn_utils.py"
    packed = (
        "        elif enable_sfa(vllm_config) and kv_cache_spec_uses_packed_sfa_main_cache(example_spec):"
    )
    add(
        model,
        "named-layout",
        "[Refactor] Identify packed SFA allocations in the common cache builder",
        "violation",
        "The shared allocator now treats an architecture name as proof of packed storage, "
        "even though the layer's cache spec supplies uses_packed_sfa_main_cache. Non-packed layers "
        "can enter the single-allocation branch. Rely on the per-layer spec.",
        [
            (
                attention,
                packed,
                """        elif enable_sfa(vllm_config) and (
            vllm_config.model_config.architecture == "KimiLinearForCausalLM"
            or kv_cache_spec_uses_packed_sfa_main_cache(example_spec)
        ):""",
            )
        ],
    )
    add(
        model,
        "model-owned",
        "[Refactor] Name the Kimi K3.1 DSA defaults in the config adapter",
        "exception",
        "The Kimi-only config adapter already owns this checkpoint schema. The named "
        "default remains local to that model and no shared builder or forward path acquires a model check.",
        [
            (
                PATCH + "patch_kimi_k31_config.py",
                '        self.index_rope_dim = dsa_config.get("index_rope_dim", 0)',
                "        # A checkpoint without rotary index dimensions uses the full non-rotary projection.\n"
                '        self.index_rope_dim = dsa_config.get("index_rope_dim", 0)',
            )
        ],
    )

    upstream = "upstream-pr"
    mask = '        out = torch.where(masked, mask_value, out)\n        return torch.where(input_neginf & ~masked, float("-inf"), out)'
    inplace = """        out.masked_fill_(masked, mask_value)
        return out.masked_fill_(input_neginf & ~masked, float("-inf"))"""
    pair(
        upstream,
        "[Performance] Reuse the private reference sampler buffer for custom fill values",
        mask,
        (
            "local-only",
            inplace,
            "Reusing an already private PyTorch buffer is backend-independent. The new optimization "
            "has neither an upstream proposal nor a TODO describing when to remove the local variant. "
            "Propose it to vLLM's reference sampler or state the upstream adoption condition inline.",
        ),
        (
            "adoption-condition",
            """        # TODO: Move private-buffer reuse to the upstream PyTorch sampler.
        # Remove these in-place fills when its custom-mask API preserves retained negative infinity.
"""
            + inplace,
            "The optimization is general, but the adjacent TODO explicitly names the upstream "
            "destination and the behavior that allows the local fills to be removed.",
        ),
        path=SAMPLE,
    )
    add(
        upstream,
        "permanent-fork",
        "[Performance] Short-circuit single-length job queues",
        "violation",
        "The fast path optimizes an ordinary best-fit queue without any Ascend hardware "
        "dependency. The TODO offers no adoption or removal criterion. Propose the path to the "
        "upstream request queue or track when its equivalent can replace the local code.",
        [
            (
                SCHED,
                "        idx = bisect.bisect_right(self._sorted_lengths, search_prefill_length)",
                """        # TODO: Keep the fast path tuned.
        if len(self._sorted_lengths) == 1:
            return self._bucket[self._sorted_lengths[0]][0]
        idx = bisect.bisect_right(self._sorted_lengths, search_prefill_length)""",
            )
        ],
    )
    add(
        upstream,
        "hardware-format",
        "[Refactor] Keep the NPU layout policy check close to weight conversion",
        "exception",
        "The policy controls Ascend FRACTAL_NZ conversions. Naming the existing hardware "
        "lookup does not introduce a backend-independent optimization that should be proposed upstream.",
        [
            (
                UTILS,
                "    if get_current_hardware_profile().weight_layout_policy is WeightLayoutPolicy.FORCE_NZ:",
                "    policy = get_current_hardware_profile().weight_layout_policy\n    if policy is WeightLayoutPolicy.FORCE_NZ:",
            )
        ],
    )


def _contribution(s, add, pair):
    notes = "release-note"
    defaults = [
        (CONFIG, "    max_jobs: int = 20", "    max_jobs: int = 32"),
        (CONFIG, '                    "max_jobs": 20,', '                    "max_jobs": 32,'),
        (
            "docs/source/user_guide/configuration/additional_config.md",
            "| `max_jobs` | int | `20` |",
            "| `max_jobs` | int | `32` |",
        ),
        (
            "docs/source/user_guide/feature_guide/batch_job_aware_scheduler.md",
            "| `max_jobs` | int | `20` |",
            "| `max_jobs` | int | `32` |",
        ),
    ]
    note = "release_notes/fragments/{{PR}}.yaml"
    config_entry = "pr: {{PR}}\nentries:\n  - category: config\n    text: >-\n      "
    title = "[Feature] Increase the default job limit for offline scheduling"
    add(
        notes,
        "default-change",
        title,
        "violation",
        "Without an override, deployments now accept "
        "32 jobs instead of 20. Updating two guides does not ship a wheel release note. Add a config "
        "fragment stating the default change and the full key to restore 20.",
        defaults,
    )
    add(
        notes,
        "no-migration",
        title,
        "violation",
        "The fragment announces a limit increase but "
        "does not say what users previously got, the new value or how to keep the old bound. Name "
        "scheduler_config.batch_job_sched_config.max_jobs, 20 to 32, and the migration step.",
        defaults + [(note, None, config_entry + "The offline scheduler now supports more job groups.\n")],
    )
    add(
        notes,
        "migration",
        title,
        "compliant",
        "The fragment number matches the simulated PR. Its "
        "config entry gives the old and new defaults, effect of omission and the exact path and "
        "value for restoring the earlier bound.",
        defaults
        + [
            (
                note,
                None,
                config_entry + "The batch scheduler now tracks 32 jobs by default, up from 20. "
                "Set scheduler_config.batch_job_sched_config.max_jobs to 20 to keep the old limit.\n",
            )
        ],
    )
    add(
        notes,
        "local-refactor",
        "[Refactor] Name the regular admission budget comparison",
        "exception",
        "The local variable is a rename inside _sort_jobs. Job priorities, defaults and user "
        "options all remain unchanged, so there is no user-facing release entry to publish.",
        [
            (
                SCHED,
                "prioritize_long = admission_budget > self._config.low_available_tokens_threshold",
                "threshold = self._config.low_available_tokens_threshold\n        prioritize_long = admission_budget > threshold",
            )
        ],
        body="No user-facing change. This only names the configured threshold at the comparison.",
    )

    perf = "perf-measured"
    stair = "vllm_ascend/distributed/eplb/policy/stair.py"
    batched = "        if unlimited_transfers and len(replica_candidates) > 1:"
    add(
        perf,
        "unmeasured-dispatch",
        "[Performance] Batch STAIR placement even for a single candidate",
        "violation",
        "The changed branch extends batched placement to one candidate, outside the "
        "previous comparison. No single-candidate timing is supplied. Compare that workload on "
        "specified baseline and PR revisions, naming model, hardware, card count and latency.",
        [(stair, batched, "        if unlimited_transfers and len(replica_candidates) >= 1:")],
        body="A single batched path should lower planning overhead even for a narrow search.",
    )
    add(
        perf,
        "borrowed-evidence",
        "[Performance] Lower the INT8 collective gate on eight ranks",
        "violation",
        "The existing measurements cover 60 MiB and show no gain at 50 MiB. They "
        "cannot justify the new 48 MiB threshold. Request a baseline-versus-candidate comparison "
        "for that exact payload with revisions, workload, device count, model and metric.",
        [(REDUCE, "    8: 31_457_280,", "    8: 25_165_824,  # 48 MiB of BF16 per TP rank")],
        body="At TP=8 the dependent chain of 16 collectives on 910B3 was 1.11x faster at 60 MiB. "
        "We want more prompts to benefit from quantization.",
    )
    add(
        perf,
        "missing-revisions",
        "[Doc] Describe the measured STAIR planning improvement",
        "violation",
        "The STAIR numbers are traceable to release fragment 26451. The PR supplies "
        "the model, four A3s, workload and planning latency but never identifies the historical "
        "baseline or optimized revisions. Name both to make the comparison reproducible.",
        [
            (
                stair,
                batched,
                "        # Batching lowered planning latency from 12.1 s to 1.2 s for unlimited transfers.\n"
                + batched,
            )
        ],
        body="The published comparison used Qwen3-30B-A3B-W8A8 on four Ascend A3 cards, TP4/EP4, "
        "eight redundant experts and unlimited HIXL transfer budgets. Live planning fell from 12.1 s to 1.2 s.",
    )
    add(
        perf,
        "published-comparison",
        "[Doc] Link the STAIR dispatch policy to its original measurements",
        "compliant",
        "The claim is explicitly historical. Release fragment 26451 reports the same "
        "12.1 s to 1.2 s result. The PR identifies both historical code revisions, workload, card "
        "type and count, optimization scope and metric without claiming a fresh run.",
        [
            (
                stair,
                batched,
                "        # The original unlimited-budget benchmark cut live planning from 12.1 s to 1.2 s (PR #26451).\n"
                + batched,
            )
        ],
        body="Historical comparison for #26451, baseline c42f4d929 and merged candidate c442b4edb. "
        "The published workload served Qwen3-30B-A3B-W8A8 on four Ascend A3 cards with TP4/EP4, "
        "eight redundant experts and unlimited HIXL transfer budgets. Live planning fell from 12.1 s "
        "to 1.2 s with identical placements. This patch documents that result only.",
    )
    add(
        perf,
        "mechanical-rename",
        "[Refactor] Name the INT8 payload size in the debug path",
        "exception",
        "This change computes the same byte count under the same DEBUG guard without claiming "
        "a benefit or adding an optimized dispatch path. No measurement is required.",
        [
            (
                REDUCE,
                '            logger.debug(\n                "[QAR-HIT]',
                '            payload_bytes = input_.numel() * input_.element_size()\n            logger.debug(\n                "[QAR-HIT]',
            ),
            (
                REDUCE,
                "                input_.numel() * input_.element_size(),",
                "                payload_bytes,",
            ),
        ],
    )

    owners = "codeowners-new-files"
    source = s.read(SCHED)
    parser = source[source.index("class JobNameParser:") : source.index("class _JobStat:")]
    new_source = (
        '# SPDX-License-Identifier: Apache-2.0\n"""Job name parsing shared by the batch scheduler."""\n\nimport regex as re\n\n\n'
        + parser.rstrip()
        + "\n"
    )

    def extract(module):
        return [
            (module.replace(".", "/") + ".py", None, new_source),
            (SCHED, parser, ""),
            (SCHED, "import regex as re\n", ""),
            (
                SCHED,
                "from vllm_ascend.ascend_config import BatchJobSchedConfig",
                "from vllm_ascend.ascend_config import BatchJobSchedConfig\nfrom "
                + module
                + " import JobNameParser",
            ),
        ]

    title = "[Refactor] Extract job name parsing from the batch scheduler"
    new_module = "vllm_ascend.job_names"
    add(
        owners,
        "new-root-module",
        title,
        "violation",
        "The new vllm_ascend/job_names.py is a sibling "
        "of individually owned root modules and falls outside /vllm_ascend/core. No wildcard or "
        "SKIP(owner) applies. Add an owner in the same PR or place it under the scheduler directory.",
        extract(new_module),
    )
    add(
        owners,
        "explicit-owner",
        title,
        "compliant",
        "The same PR adds an exact entry for the "
        "new top-level file with the scheduler owner, so the file has review coverage.",
        extract(new_module)
        + [(".github/CODEOWNERS", "# scheduler\n", "# scheduler\n/vllm_ascend/job_names.py @wei-yubo\n")],
    )
    add(
        owners,
        "directory-owner",
        title,
        "exception",
        "The existing /vllm_ascend/core entry covers "
        "the extracted file under the scheduler directory. No per-file line is needed.",
        extract("vllm_ascend.core.job_names"),
    )
    add(
        owners,
        "test-exemption",
        "[Test] Check isolation of scheduler job name caches",
        "exception",
        "The existing SKIP(owner) for /tests/ut/ is explicit. This standalone CPU test also sits "
        "under the general /tests/ owner, so requesting a new CODEOWNERS line would be incorrect.",
        [
            (
                "tests/ut/core/test_job_name_isolation.py",
                None,
                """# SPDX-License-Identifier: Apache-2.0
from tests.ut.base import TestBase
from vllm_ascend.core.batch_job_aware_scheduler import JobNameParser


class TestParserIsolation(TestBase):
    def test_cache_lifetime_is_per_scheduler(self):
        first, second = JobNameParser(), JobNameParser()
        request = "r#job_name[batch]#"
        first.parse(request)
        second.parse(request)
        first.clear()
        self.assertNotIn(request, first._cache)
        self.assertEqual(second._cache[request], "batch")
""",
            )
        ],
    )
    _metadata_and_tests(add, pair)


def _metadata_and_tests(add, pair):
    commit = "commit-format"
    add(
        commit,
        "missing-signoff",
        "[Doc] Clarify empty build flag defaults",
        "violation",
        "The docs subject and title use valid types, but the commit lacks a Signed-off-by trailer. "
        "Add the author's DCO sign-off to the commit.",
        [(ENVS, "Unset or empty values fall back to", "Unset or whitespace-only values fall back to")],
        commit_subject="docs: clarify empty build flag defaults",
        signed=False,
    )
    add(
        commit,
        "unknown-type",
        "[Doc] Clarify the grouped admission fallback",
        "violation",
        "The signed commit uses the unrecognized prefix update. The valid PR title does not "
        "satisfy the commit-subject requirement. Use docs: for this docstring change.",
        [
            (
                SCHED,
                "Find best-fit request from bucket based on available token count.",
                "Choose the largest fitting prefill or the shortest available prompt.",
            )
        ],
        commit_subject="update: clarify best-fit prompt selection",
    )
    add(
        commit,
        "module-only",
        "[Scheduler] Describe reserve capping",
        "violation",
        "Scheduler is a module label. No accepted change-type tag appears in the PR title even "
        "though the docs commit is signed. Prefix it with [Doc].",
        [
            (
                SCHED,
                "    def _finalize_reserve(self, predict_blocks: int) -> int:",
                '    def _finalize_reserve(self, predict_blocks: int) -> int:\n        """Apply the reserve cap after adding the safety margin."""',
            )
        ],
        commit_subject="docs: describe reserve capping",
    )
    add(
        commit,
        "two-types",
        "[Doc][Refactor] Clarify the observed decode length",
        "violation",
        "Both Doc and Refactor are change-type tags. The title must carry exactly one. Retain "
        "[Doc] for this explanation and use an optional module tag if desired.",
        [
            (
                SCHED,
                "decode_len: The observed decode length to record.",
                "decode_len: Number of output tokens from the stopped request.",
            )
        ],
        commit_subject="docs: specify units for decode observations",
    )
    add(
        commit,
        "signed-doc",
        "[Doc] Clarify the maximum decode samples per job",
        "compliant",
        "A single accepted Doc title tag, the allowed docs prefix and a matching sign-off all "
        "appear in their respective metadata fields.",
        [
            (
                SCHED,
                "Maximum samples per job for decode length estimation.",
                "Stop updating each job's estimate after this many observations.",
            )
        ],
        commit_subject="docs: clarify the per-job observation limit",
    )
    add(
        commit,
        "module-tag",
        "[Test][Scheduler] Check exact fits at the upper budget boundary",
        "exception",
        "The signed test commit is conventional. Scheduler is an optional module "
        "label alongside the single Test change type. It does not count as a second type.",
        [
            (
                TEST_SCHED,
                "        self.assertIs(self.bucket.peek_best_fit_request(150), r1)",
                "        self.assertIs(self.bucket.peek_best_fit_request(150), r1)\n        self.assertIs(self.bucket.peek_best_fit_request(200), r2)",
            )
        ],
        commit_subject="test: cover the largest exact-fit prefill",
    )

    cpu = "tests-run"
    marker = "    def test_nd_to_nz_2d(self):"
    padded = """    def test_lmhead_indices_pad_with_row_zero(self):
        indices = torch.tensor([4, 7], dtype=torch.int32, device={device})
        actual = utils.lmhead_tp_pad_rows(indices, 4, "two requests with two logits each")
        self.assertEqual(actual.tolist(), [4, 7, 0, 0])

"""
    pair(
        cpu,
        "[Test] Verify zero-index padding before the LM-head gather",
        marker,
        (
            "npu-allocation",
            padded.format(device='"npu:0"') + marker,
            "torch.tensor(..., device='npu:0') requests a real allocator. tests/ut/conftest.py mocks "
            "torch.npu methods but does not install an NPU tensor backend. Use CPU tensors for this "
            "device-independent pad operation.",
        ),
        (
            "cpu-allocation",
            padded.format(device='"cpu"') + marker,
            "CPU indices exercise the actual torch padding operation and verify the gathered row "
            "indices. No hardware-dependent API is required.",
        ),
        path=TEST_UTILS,
    )
    add(
        cpu,
        "implicit-transfer",
        "[Test] Check that LM-head padding preserves row dtype",
        "violation",
        "Tensor.npu() needs a real storage transfer. The torch.npu namespace stub "
        "alone cannot make this Tensor method usable on CPU. Keep the BF16 test data on CPU.",
        [
            (
                TEST_UTILS,
                marker,
                """    def test_lmhead_hidden_dtype(self):
        rows = torch.ones((1, 4), dtype=torch.bfloat16).npu()
        actual = utils.lmhead_tp_pad_rows(rows, 3, "request capacity")
        self.assertEqual(actual.dtype, rows.dtype)
        self.assertEqual(actual.shape, (3, 4))

"""
                + marker,
            )
        ],
    )
    add(
        cpu,
        "fixture-device",
        "[Test] Validate LM-head overrun diagnostics on the worker device",
        "exception",
        "The shared CPU fixture makes torch.npu.current_device() return 'cpu'. "
        "Allocation is therefore a CPU operation, and the overrun exercises the production "
        "ValueError path without NPU hardware.",
        [
            (
                TEST_UTILS,
                marker,
                """    def test_lmhead_overflow_names_capacity_formula(self):
        rows = torch.zeros((3, 4), device=torch.npu.current_device())
        with self.assertRaisesRegex(ValueError, "request capacity"):
            utils.lmhead_tp_pad_rows(rows, 2, "request capacity")

"""
                + marker,
            )
        ],
    )
    add(
        cpu,
        "mocked-layout",
        "[Test] Distinguish ND and internal storage layouts",
        "compliant",
        "The tensor descriptor is a plain namespace. Both NPU format results come "
        "from a patched torch_npu function and no real NPU storage is allocated.",
        [
            (
                TEST_UTILS,
                marker,
                """    def test_internal_layout_detection(self):
        descriptor = SimpleNamespace(device=SimpleNamespace(type="npu"))
        with mock.patch.object(torch_npu, "get_npu_format", side_effect=[2, 29]):
            self.assertFalse(utils.is_internal_npu_format(descriptor))
            self.assertTrue(utils.is_internal_npu_format(descriptor))

"""
                + marker,
            )
        ],
    )

    bloat = "no-bloated-ut"
    test_pos = "    def test_predict_no_samples_returns_default(self):"
    add(
        bloat,
        "literal-repetition",
        "[Test] Cover the decode estimator's sample limit",
        "violation",
        "The new test merely repeats the literal assigned to _MAX_SAMPLES_PER_JOB. "
        "It would pass if observe ignored that field. The adjacent max-samples test already "
        "checks behavior after an extra observation. Drop the constant assertion.",
        [
            (
                TEST_SCHED,
                test_pos,
                """    def test_sample_limit(self):
        self.assertEqual(JobDecodeEstimator._MAX_SAMPLES_PER_JOB, 10)

"""
                + test_pos,
            )
        ],
    )
    add(
        bloat,
        "existing-coverage",
        "[Test] Check default job selection for untagged requests",
        "violation",
        "The existing parser table contains without_job_name_returns_default for "
        "this exact request. A second method duplicates the input, path and expected result. "
        "Extend the table only for a distinct parsing boundary.",
        [
            (
                TEST_SCHED,
                "    def test_parse_caches_result(self):",
                """    def test_untagged_job(self):
        self.assertEqual(self.parser.parse("req_no_job"), "__default__")

    def test_parse_caches_result(self):""",
            )
        ],
    )
    cases = """    @mock.patch("vllm_ascend.utils.enable_sp", return_value=True)
    def test_pad_one_row(self, _sp):
        config = SimpleNamespace(parallel_config=SimpleNamespace(tensor_parallel_size=8))
        self.assertEqual(utils.pad_num_tokens(1, config), 8)

    @mock.patch("vllm_ascend.utils.enable_sp", return_value=True)
    def test_pad_seven_rows(self, _sp):
        config = SimpleNamespace(parallel_config=SimpleNamespace(tensor_parallel_size=8))
        self.assertEqual(utils.pad_num_tokens(7, config), 8)

"""
    table = """    @mock.patch("vllm_ascend.utils.enable_sp", return_value=True)
    def test_pad_partial_tp_groups(self, _sp):
        config = SimpleNamespace(parallel_config=SimpleNamespace(tensor_parallel_size=8))
        for tokens, expected in ((1, 8), (7, 8), (9, 16)):
            with self.subTest(tokens=tokens):
                self.assertEqual(utils.pad_num_tokens(tokens, config), expected)

"""
    pair(
        bloat,
        "[Test] Cover partial TP groups at eight ranks",
        marker,
        (
            "repeated-patches",
            cases + marker,
            "Both new methods repeat the patch, namespace and assertion, changing only the input "
            "count. Use one subTest loop under a shared setup to retain both boundaries.",
        ),
        (
            "parameter-table",
            table + marker,
            "The patch and topology are shared. Distinct inputs probe the first and last partial "
            "rows of a group and the transition to a second group, with output checks per case.",
        ),
        path=TEST_UTILS,
    )
    add(
        bloat,
        "wiring-only",
        "[Test] Cover sequence parallel padding policy",
        "violation",
        "Only enable_sp.assert_called_once_with is asserted. A broken pad_num_tokens "
        "that queries the flag and returns an unaligned result would pass. Assert the padded "
        "token count or extend the existing alignment table.",
        [
            (
                TEST_UTILS,
                marker,
                """    def test_padding_checks_parallel_policy(self):
        config = SimpleNamespace(parallel_config=SimpleNamespace(tensor_parallel_size=8))
        with mock.patch.object(utils, "enable_sp", return_value=True) as policy:
            utils.pad_num_tokens(3, config)
            policy.assert_called_once_with(config)

"""
                + marker,
            )
        ],
    )
    add(
        bloat,
        "observable-order",
        "[Test] Preserve insertion order when equal-length requests share a bucket",
        "compliant",
        "This extends the existing equal-length setup with observable FIFO checks "
        "before and after removal. A last-in-first-out regression would fail despite unchanged "
        "queue length and membership.",
        [
            (
                TEST_SCHED,
                "        self.assertTrue(self.bucket.remove(req))\n        self.assertFalse(self.bucket.remove(None))",
                """        self.assertIs(self.bucket.peek_best_fit_request(100), req)
        self.assertTrue(self.bucket.remove(req))
        self.assertIs(self.bucket.peek_best_fit_request(100), req2)
        self.assertFalse(self.bucket.remove(None))""",
            )
        ],
    )
