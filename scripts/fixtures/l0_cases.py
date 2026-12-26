"""Executable editing recipes for the cross-cutting general defect checks."""

SCHED = "vllm_ascend/core/batch_job_aware_scheduler.py"
UTILS = "vllm_ascend/utils.py"
ENVS = "vllm_ascend/envs.py"
STATE = "vllm_ascend/observability/runtime_guard/state.py"
SESSION = "vllm_ascend/distributed/kv_transfer/kv_pool/ascend_store/backend/session_tracker.py"
REDUCE = "vllm_ascend/distributed/device_communicators/int8_all_reduce.py"
TEST_SCHED = "tests/ut/core/test_batch_job_aware_scheduler.py"
TEST_ENVS = "tests/ut/config/test_envs.py"


def build(s):
    def pair(rule, title, path, before, bad, good, *, body=""):
        for kind, (key, after, reason) in (("violation", bad), ("compliant", good)):
            s.add("general#" + rule, key, title, kind, reason, [(path, before, after)], body=body)

    pair(
        "runtime-crash",
        "[Refactor] Normalize boolean build flags before parsing",
        ENVS,
        "raw = os.getenv(name)\n    if raw is None or not raw.strip():\n        return default\n    value = raw.strip()",
        (
            "unset-flag",
            "value = os.getenv(name).strip()\n    if not value:\n        return default",
            "An ordinary build leaves VERBOSE unset. Its env_variables handler calls _bool_env, where "
            "os.getenv returns None and strip raises AttributeError before the default can apply. Supply "
            "a string default before stripping.",
        ),
        (
            "empty-default",
            'value = os.getenv(name, "").strip()\n    if not value:\n        return default',
            "Unset flags supply an empty string to strip, so both absence and whitespace reach the "
            "configured default. The explicit 0 and 1 cases and invalid-value error remain intact.",
        ),
    )
    pair(
        "runtime-crash",
        "[Refactor] Simplify lookup of per-layer compression ratios",
        UTILS,
        "if compress_ratios is None or layer_idx >= len(compress_ratios):",
        (
            "spec-index",
            "if not compress_ratios or layer_idx > len(compress_ratios):",
            "The first MTP layer follows the backbone. For a config listing only N backbone ratios, "
            "extract_dsv4_layer_index maps mtp.0 to N. Index N falls through to compress_ratios[N] and "
            "raises IndexError during cache layout selection. Keep the dense default at equality.",
        ),
        (
            "backbone-only",
            "if not compress_ratios or layer_idx >= len(compress_ratios):",
            "None and an empty sequence both mean dense. With N backbone entries the first MTP index N "
            "also returns zero, and the last actual entry N-1 remains readable.",
        ),
    )
    pair(
        "logic-boundary",
        "[Refactor] Locate the largest prefill that fits the admission budget",
        SCHED,
        "idx = bisect.bisect_right(self._sorted_lengths, search_prefill_length)",
        (
            "exact-fit",
            "idx = bisect.bisect_left(self._sorted_lengths, search_prefill_length)",
            "With prompt lengths [8, 16] and budget 16, bisect_left returns 1 and the idx-1 lookup "
            "chooses 8. Regular admission should pick the largest fitting request. Use the right "
            "insertion point or explicitly include equality.",
        ),
        (
            "inclusive-budget",
            "idx = bisect.bisect_left(self._sorted_lengths, search_prefill_length + 1)",
            "Prompt lengths and token budgets are integers. Searching for the first length at least "
            "budget+1 includes exact fits. A budget below every length still selects the first bucket.",
        ),
    )
    pair(
        "logic-boundary",
        "[Refactor] Express sequence parallel padding as a token delta",
        UTILS,
        "return (num_tokens + tp_size - 1) // tp_size * tp_size",
        (
            "full-tile",
            "return num_tokens + (tp_size - num_tokens % tp_size)",
            "With SP enabled, TP=4 and an aligned capture size of 8, platform._setup_compile_backend "
            "now receives 12. The remainder-zero case must add zero, including for an empty batch. "
            "Reduce the delta modulo TP size.",
        ),
        (
            "zero-delta",
            "return num_tokens + (-num_tokens % tp_size)",
            "The modular complement is zero for aligned rows, three at TP=4 for one row, and zero "
            "for an empty batch. The early return for non-shared batches remains unchanged.",
        ),
    )
    group_api = [
        (
            SESSION,
            "current_entries: Iterable[tuple[str, int]],\n        group_id: int = 0,",
            "current_entries: Iterable[tuple[str, int]],\n        cache_group: int = 0,",
        ),
        (
            SESSION,
            "(group_id, index)) for key, index in current_entries",
            "(cache_group, index)) for key, index in current_entries",
        ),
        (SESSION, "if group == group_id]", "if group == cache_group]"),
    ]
    group_api.extend(
        (
            "tests/ut/distributed/ascend_store/test_mooncake_hybrid.py",
            f'prepare_load_entries("request", [], group_id={group})',
            f'prepare_load_entries("request", [], cache_group={group})',
        )
        for group in (0, 1)
    )
    s.add(
        "general#contract-break",
        "group-keyword",
        "[Refactor] Clarify the layerwise cache group argument",
        "violation",
        "The grouped block-key plane calls prepare_load_entries(..., group_id=group). "
        "Renaming that keyword to cache_group breaks grouped prefill with TypeError. Retain group_id "
        "or migrate the call site in the same change.",
        group_api,
    )
    s.add(
        "general#contract-break",
        "migrated-keyword",
        "[Refactor] Clarify the layerwise cache group argument",
        "compliant",
        "The grouped block-key plane passes cache_group by name after the rename. "
        "The ungrouped plane uses the unchanged default of zero, so both callers remain compatible.",
        group_api
        + [
            (
                "vllm_ascend/distributed/kv_transfer/kv_pool/ascend_store/layerwise/planes/block_key.py",
                "prepare_load_entries(request.req_id, entries, group_id=group)",
                "prepare_load_entries(request.req_id, entries, cache_group=group)",
            )
        ],
    )
    observe_api = [
        (
            SCHED,
            "def observe(self, job_name: str, decode_len: int) -> None:",
            "def observe(self, job_name: str, *, decode_len: int) -> None:",
        )
    ]
    s.add(
        "general#contract-break",
        "positional-observe",
        "[Refactor] Make observed output length keyword-only",
        "violation",
        "BatchJobAwareScheduler._free_request still supplies request.num_output_tokens positionally "
        "when a request stops naturally. The keyword-only signature fails before resource release. "
        "Update the caller or keep positional compatibility.",
        observe_api,
    )
    s.add(
        "general#contract-break",
        "named-observation",
        "[Refactor] Identify the output length at the scheduler call site",
        "compliant",
        "The existing observe signature accepts decode_len by name. Direct positional "
        "callers also remain supported because the definition is unchanged.",
        [
            (
                SCHED,
                "self._job_decode_estimator.observe(job_name, request.num_output_tokens)",
                "self._job_decode_estimator.observe(job_name, decode_len=request.num_output_tokens)",
            )
        ],
    )
    pair(
        "state-lifecycle",
        "[Refactor] Consolidate teardown of layerwise KV sessions",
        SESSION,
        "keys_to_end = self._release_active_owners_locked(req_ids)\n"
        "            for req_id in req_ids:\n                self._request_load_entries.pop(req_id, None)",
        (
            "terminal-retention",
            "keys_to_end = self.release_for_retry(req_ids)",
            "release_for_retry deliberately retains request load entries. Using it alone during terminal "
            "cleanup leaks each completed request's block map and lets a reused request ID pick up old "
            "keys in prepare_load_entries. Pop every terminal request's map under the lock.",
        ),
        (
            "retry-versus-terminal",
            "keys_to_end = self.release_for_retry(req_ids)\n"
            "            for req_id in req_ids:\n                self._request_load_entries.pop(req_id, None)",
            "The nested helper acquires the same RLock, releases active owners, and leaves the map "
            "available for retries. Only terminal cleanup then drops entries and pending ownership.",
        ),
    )
    pair(
        "state-lifecycle",
        "[Refactor] Reclaim consumed runtime guard sample stamps",
        STATE,
        "wave = q.popleft()\n            if not q:\n                self._sample_waves.pop(rid, None)\n            return wave",
        (
            "pending-output",
            "return self._sample_waves.pop(rid).popleft()",
            "When asynchronous step N+1 records the same request before output N is copied, the deque "
            "contains two stamps. Popping the dictionary entry retires N+1 with N. Remove only the "
            "oldest stamp and delete the entry once the queue is empty.",
        ),
        (
            "last-stamp",
            "if len(q) == 1:\n                del self._sample_waves[rid]\n            return q.popleft()",
            "The lock covers the size check and pop. The local deque stays alive after dictionary "
            "deletion, and a second pending wave keeps the request registered for the next take.",
        ),
    )
    pair(
        "concurrency-order",
        "[Refactor] Reuse the wave accessor while recording sample stamps",
        STATE,
        "with self._lock:\n            wave = self._wave\n            for req_id in req_ids:",
        (
            "recursive-lock",
            "with self._lock:\n            wave = self.current_wave()\n            for req_id in req_ids:",
            "WaveTracker uses threading.Lock. The first nonempty call to record_sample_waves holds "
            "that lock and calls current_wave, which tries to acquire it again on the same thread. "
            "Read the field directly inside the critical section or use a reentrant lock.",
        ),
        (
            "locked-snapshot",
            "with self._lock:\n            # current_wave takes this same lock.\n"
            "            wave = self._wave\n            for req_id in req_ids:",
            "The direct read and every append stay under one lock. No accessor attempts a nested "
            "acquisition, and asynchronous takes cannot observe partial stamp updates.",
        ),
    )
    pair(
        "concurrency-order",
        "[Refactor] Make the scale synchronization group explicit",
        REDUCE,
        "dist.all_reduce(amax, op=dist.ReduceOp.MAX, group=self.group)",
        (
            "leader-only",
            "if dist.get_rank(self.group) == 0:\n"
            "            dist.all_reduce(amax, op=dist.ReduceOp.MAX, group=self.group)",
            "For two supported TP ranks on the quantized path only rank zero enters the FP32 MAX. "
            "Rank one proceeds to the int8 SUM, so ranks issue mismatched collectives. All members "
            "must enter MAX then SUM in the same order.",
        ),
        (
            "all-members",
            "scale_group = self.group\n        dist.all_reduce(amax, op=dist.ReduceOp.MAX, group=scale_group)",
            "Both scale MAX and payload SUM run on the same communicator in the same order for every "
            "participating rank. No rank-local guard alters collective participation.",
        ),
    )
    pair(
        "silent-corruption",
        "[Refactor] Trim draft logits using a tensor view",
        "vllm_ascend/worker/v2/spec_decode/lmhead_tp_utils.py",
        "return logits[:num_logits]",
        (
            "padded-tail",
            "return logits[-num_logits:]",
            "lmhead_tp_pad_rows appends zeros. For two real rows padded to four, the suffix hands the "
            "sampler two padding logits as normal data, and -0 selects the full tensor. Trim the leading "
            "num_logits rows instead.",
        ),
        (
            "unpadded-prefix",
            "return logits.narrow(0, 0, num_logits)",
            "Narrowing from zero returns the original rows in order and yields an empty view at count "
            "zero. No padding can reach the cache or the sampler.",
        ),
    )
    pair(
        "silent-corruption",
        "[Refactor] Include the flag name in build option diagnostics",
        ENVS,
        """raise ValueError(f"Invalid value for environment variable {name}: {raw!r}. Expected '0' or '1'.")""",
        (
            "ignored-flag",
            "return default",
            "COMPILE_CUSTOM_KERNELS=off is invalid. Returning its True default silently builds kernels "
            "despite a bad setting. Preserve rejection of nonempty values other than 0 and 1 with "
            "an error naming the variable.",
        ),
        (
            "explicit-error",
            """raise ValueError(f"{name} must be '0' or '1', got {raw!r}")""",
            "An invalid nonempty flag still fails with the variable and supplied value in the "
            "diagnostic. Only unset and whitespace-only flags use the default.",
        ),
    )
    pair(
        "test-validity",
        "[Test] Cover the job limit reached during decode observation",
        TEST_SCHED,
        """with self.assertRaises(RuntimeError) as ctx:
            estimator.observe("job3", 100)
        self.assertIn("Maximum number of jobs", str(ctx.exception))""",
        (
            "mocked-limit",
            """with patch.object(estimator, "observe", side_effect=RuntimeError("Maximum number of jobs")):
            with self.assertRaisesRegex(RuntimeError, "Maximum number of jobs"):
                estimator.observe("job3", 100)""",
            "The mock raises its own RuntimeError regardless of JobDecodeEstimator.observe. Removing "
            "the production max_jobs check would still pass. Call the real estimator after filling "
            "its two job slots.",
        ),
        (
            "real-limit",
            """with self.assertRaisesRegex(RuntimeError, "Maximum number of jobs"):
            estimator.observe("job3", 100)
        self.assertEqual(set(estimator.get_stats()), {"job1", "job2"})""",
            "The third distinct job goes through production validation. The error message and the "
            "unchanged two-job stats verify both rejection and atomicity.",
        ),
    )
    pair(
        "test-validity",
        "[Test] Exercise boolean parsing with whitespace-only exports",
        TEST_ENVS,
        'os.environ[var_name] = ""\n                    self.assertIs(getattr(envs_ascend, var_name), expected_default)',
        (
            "forgotten-input",
            """for value in ("", "  ", "\\t"):
                        os.environ[var_name] = ""
                        self.assertIs(getattr(envs_ascend, var_name), expected_default)""",
            "The loop writes the empty string every time, so a regression rejecting spaces or tabs "
            "would pass the advertised whitespace coverage. Write the current loop value before "
            "reading the handler.",
        ),
        (
            "distinct-inputs",
            """for value in ("", "  ", "\\t"):
                        os.environ[var_name] = value
                        self.assertIs(getattr(envs_ascend, var_name), expected_default)""",
            "Both boolean handlers read each actual export. An implementation that only defaults the "
            "literal empty string now fails on spaces and tabs, and finally restores the environment.",
        ),
    )
    pair(
        "claim-mismatch",
        "[Doc] Describe fallback behavior for oversized prompts",
        SCHED,
        '"""Find best-fit request from bucket based on available token count."""',
        (
            "oversized-rejected",
            '"""Return None when every queued prompt exceeds the token budget."""',
            "For a nonempty bucket containing only a length-10 prompt and a budget of 4, bisect_right "
            "returns zero. The second lookup returns the first request for chunking. Document the "
            "smallest oversized fallback instead of promising None.",
        ),
        (
            "oversized-fallback",
            '"""Prefer the largest prompt that fits, or the shortest prompt if none fit."""',
            "The idx-1 path chooses the greatest fitting length and the idx=0 fallback chooses the "
            "smallest queued length. Empty buckets still return None.",
        ),
    )
    pair(
        "claim-mismatch",
        "[Doc] Clarify the supported values in environment errors",
        ENVS,
        """Expected '0' or '1'.""",
        (
            "word-booleans",
            """Expected '0', '1', 'true' or 'false'.""",
            "The parser only checks the two numeric strings. Exporting VERBOSE=true will raise the "
            "very error that recommends true. List only 0 and 1 in the message.",
        ),
        (
            "numeric-booleans",
            """Use '0' to disable or '1' to enable.""",
            "Both documented tokens map to the corresponding bool in _bool_env. Surrounding spaces "
            "are still stripped and the message makes no further acceptance claim.",
        ),
    )
