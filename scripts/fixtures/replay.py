"""Reachable GDN Verify, grouped Commit, transfer and warmup changes."""


def build(s):
    state = "vllm_ascend/worker/v2/model_states/mamba_hybrid.py"
    model = "vllm_ascend/models/qwen4_exp/model_state.py"
    meta = "vllm_ascend/attention/gdn_recoverssm_metadata.py"
    shared = "vllm_ascend/attention/recoverssm_metadata.py"
    ctx = "vllm_ascend/attention/recoverssm_gdn.py"
    gdn = "vllm_ascend/attention/gdn.py"
    op = "vllm_ascend/ops/tilelang/gdn_recoverssm_adapter.py"
    verify = "vllm_ascend/ops/tilelang/gdn_recoverssm/verify.py"
    plan = "vllm_ascend/ops/triton/mamba/prepare_commit_plan.py"
    transfer = "vllm_ascend/distributed/kv_transfer/kv_p2p/mooncake/base_worker.py"
    docs = "vllm_ascend/ops/tilelang/docs/gdn_recoverssm.md"
    tests = "tests/ut/ops/tilelang/test_tilelang_gdn_dispatch.py"
    backend = "tests/ut/models/test_qwen_gdn_recoverssm_backend.py"
    nightly = "tests/e2e/nightly/single_node/ops/tilelang/test_tilelang_gdn_recoverssm.py"

    def add(rule, *args, **kwargs):
        s.add("L2-replay-ssm#" + rule, *args, **kwargs)

    record = "self.recoverssm.record_step(self.attn_metadata, attn_groups, for_capture=for_capture)"
    add(
        "pinned-upstream",
        "record-full",
        "[Refactor] Treat FULL graph metadata as capture state",
        "violation",
        "At vLLM cd32c411e0 RecoverSSMState.record_step clears the recorded group list for capture. A real FULL replay still needs its post-sampling Commit. Suppressing the list here leaves the checkpoint unchanged for the next decode. Pass the actual capture flag.",
        [
            (
                state,
                record,
                """self.recoverssm.record_step(
                self.attn_metadata, attn_groups, for_capture=for_capture or cudagraph_mode == CUDAGraphMode.FULL
            )""",
            )
        ],
    )
    add(
        "pinned-upstream",
        "group-arguments",
        "[Refactor] Identify the recorded RecoverSSM attention groups explicitly",
        "compliant",
        "On cd32c411e0 record_step accepts attn_metadata, attn_groups and keyword-only for_capture. The same group list reaches groups_with_metadata_builders once. The inherited postprocessor retains the current step for live replays.",
        [
            (
                state,
                record,
                """self.recoverssm.record_step(
                attn_metadata=self.attn_metadata, attn_groups=attn_groups, for_capture=for_capture
            )""",
            )
        ],
    )
    post = """        if commit.block_table is None:
            return None
        assert commit.num_computed_tokens is not None
        assert commit.block_size is not None
        return RecoverSSMPostprocessMetadata(
            num_spec_decodes=num_spec_decodes,
            request_indices=commit.request_indices,
            block_table=commit.block_table,
            num_computed_tokens=commit.num_computed_tokens,
            block_size=commit.block_size,
        )"""
    add(
        "pinned-upstream",
        "align-return",
        "[Refactor] Finish GDN postprocessing at grouped Commit",
        "violation",
        "At cd32c411e0 RecoverSSMState.commit_step skips _postprocess_recoverssm_align_kernel when the callback returns None. Aligned caches need the running column and next-step acceptance bias reset even after the operator wrote the checkpoint. Restore the metadata result for aligned groups.",
        [(meta, post, "        return None")],
    )
    add(
        "pinned-upstream",
        "postprocess-map",
        "[Refactor] Bind the aligned sampler mapping before GDN postprocessing",
        "compliant",
        "The callback still returns the same original sampler rows to the pinned cd32c411e0 postprocessing kernel. The no-table branch correctly returns None after Commit. No state is advanced a second time.",
        [
            (
                meta,
                post,
                post.replace(
                    "        return RecoverSSMPostprocessMetadata(",
                    "        sampler_rows = commit.request_indices\n        return RecoverSSMPostprocessMetadata(",
                ).replace("request_indices=commit.request_indices", "request_indices=sampler_rows"),
            )
        ],
    )

    owner = "        gdn_ops.gdn_recoverssm_commit("
    add(
        "reuse-operator-interface",
        "split-groups",
        "[Refactor] Prepare RecoverSSM commit state separately for each layer",
        "violation",
        "The pinned runner schedules one callback per group. GDNRecoverSSMCommitContext.create already builds one table covering all its layers. Building singleton contexts repeats address-table construction and plan launches on every step, and drops each prepared TileLang layout. Cache one group and submit it once.",
        [
            (
                meta,
                """        context = self.recoverssm_context
        assert context is not None
        num_spec_decodes = self.num_spec_decodes
        context.commit(
            num_accepted_tokens,
            commit.state_indices[:num_spec_decodes, 0],
            commit.query_start_loc[: num_spec_decodes + 1],
            request_indices=commit.request_indices,
            block_table=commit.block_table,
            num_computed_tokens=commit.num_computed_tokens,
            mamba_block_size=commit.block_size,
        )""",
                """        context = self.recoverssm_context
        assert context is not None
        num_spec_decodes = self.num_spec_decodes
        for cache in context.layer_caches:
            single = GDNRecoverSSMCommitContext(
                layer_caches=(cache,),
                commit_plan=context.commit_plan,
                spec_query_len=context.spec_query_len,
                conv_history_len=context.conv_history_len,
                conv_shared_dim_stride=cache.conv_dim_stride,
                _conv_cache_address_stride_table=_create_conv_cache_address_stride_table((cache,)),
                _state_commit_cache_address_stride_table=_create_state_commit_cache_address_stride_table((cache,)),
            )
            single.commit(
                num_accepted_tokens,
                commit.state_indices[:num_spec_decodes, 0],
                commit.query_start_loc[: num_spec_decodes + 1],
                request_indices=commit.request_indices,
                block_table=commit.block_table,
                num_computed_tokens=commit.num_computed_tokens,
                mamba_block_size=commit.block_size,
            )""",
            ),
            (
                meta,
                "from vllm_ascend.attention.recoverssm_gdn import GDNRecoverSSMCommitContext",
                """from vllm_ascend.attention.recoverssm_gdn import (
    GDNRecoverSSMCommitContext,
    _create_conv_cache_address_stride_table,
    _create_state_commit_cache_address_stride_table,
)""",
            ),
        ],
    )
    fallback = "        verify = _triton_recurrent_verify"
    add(
        "reuse-operator-interface",
        "raw-triton",
        "[Refactor] Use the Triton entry point directly for recurrent Verify",
        "violation",
        "The adapter accepts strided packed inputs. The existing recurrent wrapper preserves packed token pitch while making non-dense head views and gates legal for the Triton implementation. Calling the raw launcher bypasses those conversions on fallback. Retain the common wrapper.",
        [(op, fallback, "        verify = _triton_verify")],
    )
    add(
        "reuse-operator-interface",
        "one-commit",
        "[Refactor] Name grouped GDN Commit inputs at the operator boundary",
        "compliant",
        "Both prepared TileLang descriptors and the fallback Triton plan use the same adapter signature. Naming the three tensors preserves their order, request mapping, convolution policy and a single call per scheduled group.",
        [
            (
                ctx,
                owner
                + "\n            self,\n            num_accepted_tokens,\n            state_indices,\n            query_start_loc,",
                owner
                + "\n            self,\n            num_accepted_tokens=num_accepted_tokens,\n            state_indices=state_indices,\n            query_start_loc=query_start_loc,",
            )
        ],
    )
    add(
        "reuse-operator-interface",
        "gates",
        "[Refactor] Prepare mixed-batch GDN gates from the selected non-draft rows",
        "compliant",
        "In the mixed RecoverSSM branch a_non_spec and b_non_spec already contain the same index_select results. Reuse them for fused_gdn_gating while keeping raw projections for the shared Verify entry, which computes its own gates.",
        [
            (
                gdn,
                """                    a.index_select(0, non_spec_token_indx),
                    b.index_select(0, non_spec_token_indx),
                    self.dt_bias,""",
                """                    a_non_spec,
                    b_non_spec,
                    self.dt_bias,""",
            )
        ],
    )

    init = (
        'context.commit_layout = gdn_ops.prepare_gdn_commit(context, getattr(layers[0], "vllm_config", None))'
    )
    resolve = "kernels = _resolve_ops(reference.checkpoint, reference.num_key_heads, context.spec_query_len)"
    add(
        "operator-ownership",
        "context-cache",
        "[Performance] Reuse a resolved GDN kernel set for grouped Commit",
        "violation",
        "The context now stores the result of a private operator resolver and Commit reads that cached executable. This outlives operator cache changes and duplicates the device-local cache. Keep only prepared tensor descriptors on the context and resolve within the operator.",
        [
            (
                ctx,
                init,
                init
                + """
        if context.commit_layout is not None:
            first = layer_caches[0]
            context.commit_kernels = gdn_ops._resolve_ops(first.checkpoint, first.num_key_heads, spec_query_len)""",
            ),
            (op, resolve, "kernels = context.commit_kernels"),
        ],
    )
    add(
        "operator-ownership",
        "callback",
        "[Performance] Bind the grouped Commit entry point during context creation",
        "violation",
        "An injected dispatch callback still belongs to the operator. The context saves a bound backend method and the adapter invokes it on every Commit instead of resolving through its cache. Store only the plan and layout data on the context.",
        [
            (
                ctx,
                init,
                init
                + """
        if context.commit_layout is not None:
            first = layer_caches[0]
            context.launch_commit = gdn_ops._resolve_ops(first.checkpoint, first.num_key_heads, spec_query_len).commit""",
            ),
            (
                op,
                resolve
                + """
        if kernels is None:
            raise RuntimeError("GDN backend changed after cache preparation")
        kernels.commit(""",
                "context.launch_commit(",
            ),
        ],
    )
    add(
        "operator-ownership",
        "packing",
        "[Refactor] Normalize GDN query heads in the attention layer",
        "violation",
        "The caller uses a provider flag to force three dense tensors before Verify. This duplicates the recurrent wrapper's stride checks and copies compatible packed views. Pass the original views to the operator and let the selected implementation adapt them.",
        [
            (
                gdn,
                "                core_attn_out_spec = gdn_recoverssm_verify(",
                """                if not use_tilelang:
                    query_spec = query_spec.contiguous()
                    key_spec = key_spec.contiguous()
                    value_spec = value_spec.contiguous()
                core_attn_out_spec = gdn_recoverssm_verify(""",
            )
        ],
    )
    add(
        "operator-ownership",
        "layout-only",
        "[Refactor] Separate convolution and state tables in GDN context setup",
        "exception",
        "The context prepares and retains device tensor addresses and strides. Both Commit implementations consume those tables to locate physical pages. The data belongs with the group and carries neither a provider choice nor a launch callback.",
        [
            (
                ctx,
                "        context = cls(\n            layer_caches=layer_caches,",
                """        conv_table = _create_conv_cache_address_stride_table(layer_caches)
        state_table = _create_state_commit_cache_address_stride_table(layer_caches)
        context = cls(
            layer_caches=layer_caches,""",
            ),
            (
                ctx,
                "_conv_cache_address_stride_table=_create_conv_cache_address_stride_table(layer_caches),",
                "_conv_cache_address_stride_table=conv_table,",
            ),
            (
                ctx,
                "_state_commit_cache_address_stride_table=_create_state_commit_cache_address_stride_table(layer_caches),",
                "_state_commit_cache_address_stride_table=state_table,",
            ),
        ],
    )
    add(
        "operator-ownership",
        "provider-cache",
        "[Refactor] Name the local value head count in GDN kernel lookup",
        "compliant",
        "The value-head count derives from the actual checkpoint inside the operator and remains part of the device-local cache key. No model, layer or context is exposed to the resolved kernel.",
        [
            (
                op,
                "return _tilelang_ops(checkpoint.device, hk, checkpoint.shape[1], checkpoint.dtype, window)",
                "local_value_heads = checkpoint.shape[1]\n    return _tilelang_ops(checkpoint.device, hk, local_value_heads, checkpoint.dtype, window)",
            )
        ],
    )

    endpoint = "tl.maximum(final_num_computed - 1, 0) // mamba_block_size"
    add(
        "state-contract",
        "boundary",
        "[Refactor] Derive the final state column from the completed length",
        "violation",
        "At 62 computed tokens plus two accepted and block size 64, the last accepted token belongs to column zero. Dividing 64 directly selects column one while the upstream running column remains zero. Index the last accepted token with the minus-one adjustment.",
        [(plan, endpoint, "tl.maximum(final_num_computed, 0) // mamba_block_size")],
    )
    accepted = "commit_len = tl.minimum(tl.maximum(num_accepted, 0), query_len)"
    add(
        "state-contract",
        "empty-prefix",
        "[Refactor] Normalize the minimum accepted count for Mamba state",
        "violation",
        "The neutral next-step bias of one is separate from the current Commit count. For zero accepted tokens in a nonempty span the change replays one rejected record and compacts its history. Keep zero valid and let the plan suppress writes.",
        [(plan, accepted, accepted.replace("num_accepted, 0", "num_accepted, 1"))],
    )
    mapping = "num_accepted_ptr + request_idx * stride_num_accepted"
    add(
        "state-contract",
        "interleaved",
        "[Performance] Load sampler counts in speculative row order",
        "violation",
        "For original rows [prefill, decode, decode], compact spec rows [0,1] map to sampler rows [1,2]. Using spec_idx reads the prefill count for the first decode and shifts the next prefix. Use request_idx for sampler data and spec_idx for compact offsets.",
        [(plan, mapping, "num_accepted_ptr + spec_idx * stride_num_accepted")],
    )
    wire = "return replace(spec, shapes=spec.shapes[:-1], dtypes=spec.dtypes[:-1])"
    add(
        "state-contract",
        "transfer-records",
        "[Refactor] Use the complete GDN page layout for Mooncake transfers",
        "violation",
        "The third FP32 replay page holds per-decode Verify scratch. Including it in the wire descriptor exports transient records with persistent convolution and checkpoint data and can overwrite local replay state. Exclude the third shape and dtype together.",
        [(transfer, wire, "return spec")],
    )
    add(
        "state-contract",
        "persistent-prefix",
        "[Refactor] Name the persistent GDN transfer states explicitly",
        "compliant",
        "After the GDN and three-state checks, the first two entries are convolution and checkpoint. Both shapes and dtypes keep the same prefix, retaining local FP32 replay storage and leaving other Mamba types alone.",
        [
            (
                transfer,
                wire,
                """persistent_states = 2  # Convolution history and the accepted checkpoint.
    return replace(spec, shapes=spec.shapes[:persistent_states], dtypes=spec.dtypes[:persistent_states])""",
            )
        ],
    )
    prefix = "if num_spec_decodes == 0 or int(rows[-1]) == num_spec_decodes - 1:"
    add(
        "state-contract",
        "prefix-map",
        "[Refactor] Skip sampler row transfer for identity prefixes",
        "exception",
        "The producer uses nonzero on a one-dimensional mask, yielding sorted unique nonnegative rows. With the count checked, a last row equal to count minus one proves the identity prefix. A gap still materializes the real int32 map. Empty input avoids indexing.",
        [
            (
                shared,
                prefix,
                """if not num_spec_decodes:
        return None
    if int(rows[-1]) + 1 == num_spec_decodes:""",
            )
        ],
    )

    eligible = (
        "if kernels is not None and kernels.can_use_chunked_verify(q, k, checkpoint_state, spec_query_len):"
    )
    add(
        "algorithm-selection",
        "batch-threshold",
        "[Performance] Prefer recurrent GDN Verify for small local batches",
        "violation",
        "A cutoff of eight state rows diverts otherwise legal chunked calls. Batch size can include graph padding and says nothing about the measured crossover at each live window and local head count. Remove this unsubstantiated threshold or supply a matched algorithm sweep.",
        [
            (
                op,
                eligible,
                """if (
        kernels is not None
        and state_indices.numel() >= 8
        and kernels.can_use_chunked_verify(q, k, checkpoint_state, spec_query_len)
    ):""",
            )
        ],
        body="Use a smaller launch for low-concurrency serving. The proposed boundary follows the usual eight-request graph bucket.",
    )
    add(
        "algorithm-selection",
        "storage-window",
        "[Performance] Derive the GDN Verify window from packed token rows",
        "violation",
        "Packed token count divided by row count is an average, not the configured replay pitch or a bound on each live span. With spans [1, 3] and W=4 it selects W=2, which can disagree with the replay layout and later Commit. Preserve the configured capacity and use offsets for each request.",
        [
            (
                op,
                "    kernels = _resolve_ops(checkpoint_state, q.shape[2], spec_query_len) if use_tilelang else None",
                """    if state_indices.numel():
        spec_query_len = q.shape[1] // state_indices.numel()
    kernels = _resolve_ops(checkpoint_state, q.shape[2], spec_query_len) if use_tilelang else None""",
            )
        ],
    )
    qk = "        and _aligned_qk(q)\n        and _aligned_qk(k)"
    add(
        "algorithm-selection",
        "key-offset",
        "[Performance] Check the query view once for packed GDN Verify",
        "violation",
        "Matching shapes do not guarantee matching storage offsets. An aligned Q and K sliced one BF16 element into another allocation cannot both use the Cube copy path. Keep both runtime alignment checks so an unaligned K reaches recurrent Verify.",
        [(verify, qk, "        and _aligned_qk(q)")],
    )
    add(
        "algorithm-selection",
        "geometry",
        "[Refactor] Express the chunked GDN head limit in vector threads",
        "exception",
        "Each head consumes 64 vector threads and the available 256 allow at most four. Multiplication expresses the same resource limit and preserves fallback for larger supported GQA ratios. This boundary has a kernel contract independent of benchmark results.",
        [
            (
                verify,
                "heads_per_key > _VECTOR_THREADS // _VALUE_ROWS_PER_SID",
                "heads_per_key * _VALUE_ROWS_PER_SID > _VECTOR_THREADS",
            )
        ],
    )
    add(
        "algorithm-selection",
        "views",
        "[Refactor] Group the Q and K alignment checks in chunked Verify",
        "compliant",
        "The same view predicate is evaluated for both tensors after the immutable layout and dtype checks. The first misaligned view still causes a recurrent fallback, with no batch or deployment threshold.",
        [(verify, qk, "        and all(_aligned_qk(view) for view in (q, k))")],
    )

    storage = "storage = torch.empty((_COMMIT_PLAN_ROWS, max_num_reqs), dtype=torch.int32, device=device)"
    add(
        "added-complexity",
        "spare-plan",
        "[Performance] Double the Commit plan allocation for consecutive steps",
        "violation",
        "The grouped operator only receives the first plan and overwrites its live prefix each step. The unreferenced half pins an additional 6 × max_num_reqs × 4 bytes per group with no overlap or reduced dispatch. Restore one allocation and measure any proposed overlap separately.",
        [
            (
                ctx,
                storage,
                """plans = torch.empty((2, _COMMIT_PLAN_ROWS, max_num_reqs), dtype=torch.int32, device=device)
        storage = plans[0]""",
            )
        ],
    )
    add(
        "added-complexity",
        "warm-twice",
        "[Performance] Prime Qwen4 GDN operators before KV cache setup",
        "violation",
        "The added full registry traversal runs before the parent finalizes cache strides. It can skip unbound caches or register obsolete layout keys, then the existing traversal still registers final layouts. No serving miss is tied to the extra pass. Retain only the post-initialization registration.",
        [
            (
                model,
                "        super().initialize_kv_cache(kv_cache_config, block_tables)",
                """        if self.recoverssm is not None:
            from vllm_ascend.attention.recoverssm_gdn import prepare_gdn_recoverssm

            prepare_gdn_recoverssm(self.vllm_config, kv_cache_config)
        super().initialize_kv_cache(kv_cache_config, block_tables)""",
            )
        ],
    )
    add(
        "added-complexity",
        "warm-offset",
        "[Refactor] Group GDN warmup layouts by tensor pitch",
        "violation",
        "Equal strides do not imply equal BF16 alignment. The registration lookup now tests the first layer's offset for every layout, so a misaligned first checkpoint can suppress warmup for an eligible later layer. Preserve the real per-layer offset or its proven alignment class and check for serving JIT misses.",
        [
            (
                op,
                "            cache.checkpoint.storage_offset(),",
                "            first_cache.checkpoint.storage_offset(),",
            )
        ],
    )
    add(
        "added-complexity",
        "plan-views",
        "[Refactor] Unpack the six reusable GDN Commit plan views",
        "compliant",
        "Unbinding the existing contiguous int32 allocation creates the same six views in kernel field order. It adds no second backing store, group, registration or per-step copy.",
        [
            (
                ctx,
                """        return cls(
            storage=storage,
            commit_lens=storage[0],
            state_commit_lens=storage[1],
            boundary_commit_lens=storage[2],
            final_state_indices=storage[3],
            boundary_state_indices=storage[4],
            boundary_recovery_lens=storage[5],
        )""",
                """        total, state, boundary, final_ids, boundary_ids, recovery = storage.unbind(0)
        return cls(
            storage=storage,
            commit_lens=total,
            state_commit_lens=state,
            boundary_commit_lens=boundary,
            final_state_indices=final_ids,
            boundary_state_indices=boundary_ids,
            boundary_recovery_lens=recovery,
        )""",
            )
        ],
    )

    intro = '"""GDN Chunked Verify with Triton recurrence for unsupported layouts."""'
    add(
        "terminology",
        "cube",
        "[Doc] Describe the GDN projection stage in the operator module",
        "violation",
        "The same chunked verification is renamed after a Cube hardware operation, so the module description no longer matches supports_chunked_verify or the guide. Keep chunked Verify as the algorithm name and explain where Cube executes projections.",
        [(verify, intro, '"""GDN Cube Verify with Triton recurrence for unsupported layouts."""')],
    )
    add(
        "terminology",
        "provider",
        "[Doc] Identify the GDN Verify variants in the hardware guide",
        "violation",
        "The guide replaces the algorithm name with the backend and even calls recurrent verification a backend alternative. TileLang implements chunked Verify and Triton implements recurrent Verify here. Preserve those algorithm names distinctly from the provider labels.",
        [
            (docs, "**Chunked Verify** supports MTP1", "**TileLang Verify** supports MTP1"),
            (docs, "[Triton Recurrent Verify]", "[Triton Verify]"),
        ],
    )
    add(
        "terminology",
        "algorithm",
        "[Doc] Explain the GDN Verify algorithm and backend split",
        "compliant",
        "This keeps the established chunked and recurrent Verify names, identifies Cube as the projection hardware and separates both implementations from the common replay format.",
        [
            (
                verify,
                intro,
                '"""TileLang chunked Verify for GDN, with Cube projections and a Triton recurrent Verify fallback."""',
            ),
            (
                docs,
                "TileLang Verify rejects incompatible inputs.",
                "The TileLang implementation of chunked Verify rejects incompatible inputs.",
            ),
        ],
    )

    threshold = "There is no batch-size threshold."
    add(
        "performance-evidence",
        "feature-baseline",
        "[Doc] Explain when to use chunked Verify for Qwen4 serving",
        "violation",
        "Disabling ReplaySSM changes storage, Commit and sampling-side work together. It cannot identify a crossover between two Verify algorithms or establish universal superiority. Compare recurrent and chunked Verify directly on matched precision, topology, live lengths, batches and heads with warmup, parity and latency data.",
        [(docs, threshold, "Chunked Verify is faster for every supported batch size.")],
        body="Use the end-to-end comparison against ReplaySSM disabled as the basis for choosing the verification algorithm. The proposed comparison uses the default serving launch.",
    )
    group = "A group shares one acceptance plan across layers."
    add(
        "performance-evidence",
        "launch-count",
        "[Doc] Estimate launch overhead for grouped GDN Commit",
        "violation",
        "Grouping makes the number of Commit calls scale with groups. It does not turn the BF16 plan, compact and state launches into one kernel. Count groups, calls and launches in a slow step and separate host dispatch, device work, idle gaps and JIT before attributing a serving stall.",
        [(docs, group, "A group performs the complete state update in a single kernel launch.")],
        body="The grouped interface rules out Commit launch overhead as a source of inter-token latency. This assessment uses the number of Python calls per step.",
    )
    add(
        "performance-evidence",
        "measurement-plan",
        "[Doc] Scope GDN Verify comparisons to the tested shapes",
        "compliant",
        "The proposed procedure compares the algorithms directly, varies live spans independently from capacity, and separates warm serving from compilation. It reports unsupported inputs and permits no observed crossover. No speedup or threshold is asserted.",
        [
            (
                docs,
                "## Test Cases",
                """## Comparing Verify implementations

Keep the model revision, hardware, topology, precision and input tensors fixed. Run recurrent and chunked Verify on the same pages and check output and replay parity. Warm both paths and report compilation separately.

Sweep live spans from one token through the configured window, local batch sizes and local head counts. Sample both sides of any apparent crossover. Report warm operator latency, serving throughput, time per output token and tail latency. List unsupported layouts and the measured range if the curves never cross.

## Test Cases""",
            )
        ],
    )

    page_test = '(0, [0, 2, 4], "checkpoint page")'
    add(
        "test-reuse",
        "same-rejection",
        "[Test] Exercise request offsets with empty GDN page storage",
        "violation",
        "Both new rows still have zero checkpoint pages. Validation fails before examining the offset variation, repeating the same observable failure. Keep one missing-page case and retain the independent request-span case.",
        [
            (
                tests,
                page_test,
                page_test + ', (0, [0, 1, 3], "checkpoint page"), (0, [0, 0, 2], "checkpoint page")',
            )
        ],
    )
    add(
        "test-reuse",
        "private-wiring",
        "[Test] Pin the GDN provider cache implementation",
        "violation",
        "The public Verify and Commit path already checks that a single kernel resolution serves the workload. Asserting a private functools hit count also fixes the exact number of internal lookups, which can change while reuse remains correct. Retain the observable resolution and output checks.",
        [
            (
                backend,
                "        resolve.assert_called_once()",
                "        resolve.assert_called_once()\n        assert provider._tilelang_ops.cache_info().hits == 4",
            )
        ],
    )
    add(
        "test-reuse",
        "key-alignment",
        "[Test] Exercise an unaligned key view in chunked Verify dispatch",
        "compliant",
        "The existing eligibility test covers only immutable checkpoint alignment. These live views have identical shape and stride, but a one-element K offset violates the BF16 copy alignment. The paired positive and negative calls isolate the runtime boundary without another launch.",
        [
            (
                tests,
                '    assert not supports(4, "bfloat16", 4, (stride[0] + 1, *stride[1:]), 0)',
                """    assert not supports(4, "bfloat16", 4, (stride[0] + 1, *stride[1:]), 0)
    state = torch.empty(2, 8, 128, 128, dtype=torch.bfloat16)
    query = torch.empty(1, 4, 2, 128, dtype=torch.bfloat16)
    storage = torch.empty(query.numel() + 1, dtype=query.dtype)
    assert verify.can_use_chunked_verify(query, storage[:-1].view_as(query), state, 4)
    assert not verify.can_use_chunked_verify(query, storage[1:].view_as(query), state, 4)""",
            )
        ],
    )
    add(
        "test-reuse",
        "replay-tail",
        "[Test] Check replay records before the second padded Verify call",
        "compliant",
        "The existing nightly test checks the combined replay buffer only after a second call. The first call borrows a caller-owned output and could corrupt live records that the second invocation overwrites. Checking immediately captures that failure without another kernel launch.",
        [
            (
                nightly,
                "    assert (output[:, active:] == 13.0).all()",
                "    assert (output[:, active:] == 13.0).all()\n    torch.testing.assert_close(replay.cpu(), expected_replay, atol=2e-4, rtol=2e-4)",
            )
        ],
    )
