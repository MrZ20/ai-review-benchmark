"""Independent ACL graph, replay, capture and recovery changes."""


def build(s):
    platform = "vllm_ascend/platform.py"
    config = "vllm_ascend/ascend_config.py"
    runner = "vllm_ascend/worker/v2/model_runner.py"
    manager = "vllm_ascend/worker/v2/aclgraph_utils.py"
    graph = "vllm_ascend/compilation/acl_graph.py"
    breakable = "vllm_ascend/compilation/breakable_aclgraph.py"
    static = "vllm_ascend/compilation/static_kernel.py"
    tasks = "vllm_ascend/compilation/updatable_graph.py"
    retry = "vllm_ascend/worker/sentinel/graph_recovery.py"
    attn = "vllm_ascend/attention/attention_v1.py"
    mla = "vllm_ascend/attention/mla_v1.py"
    mistral = "vllm_ascend/models/mistral5/attention.py"
    step = "vllm_ascend/models/step5/model.py"
    tests = "tests/ut/worker/test_hbm_recapture_port.py"

    def add(rule, *args, **kwargs):
        s.add("L2-graph-mode#" + rule, *args, **kwargs)

    fusion = "vllm_ascend/compilation/passes/muls_add_pass.py"
    pattern = "class MulsAddSharedFirstPattern(MulsAddPattern):"
    add(
        "new-models",
        "extend-fusion",
        "[Performance] Match scalar-first MoE scaling in graph fusion",
        "violation",
        "The new registered FX pattern extends the torch.compile fusion path. Give one non-blocking reminder to target Breakable ACLGraph for new functionality. Do not turn this into a detailed fusion-pass audit.",
        [
            (
                fusion,
                pattern,
                """class ScalarFirstMulsAddPattern(MulsAddPattern):
    def get_pattern(self):
        def pattern(x: torch.Tensor, y: torch.Tensor):
            return self.scale * x + y

        return pattern


"""
                + pattern,
            ),
            (
                fusion,
                "        for pattern_type in (\n            MulsAddPattern,",
                "        for pattern_type in (\n            MulsAddPattern,\n            ScalarFirstMulsAddPattern,",
            ),
        ],
    )
    arch = '        "DeepseekV41ForCausalLM",\n    }'
    add(
        "new-models",
        "breakable-opt-in",
        "[Feature] Select Breakable ACLGraph for Mistral 5 Nano piecewise execution",
        "compliant",
        "Both supported Mistral 5 architecture names now participate in the existing Breakable allowlist. The model already supplies eager attention boundaries. Explicit eager, unsupported speculation and full-prefill restrictions still apply.",
        [
            (
                platform,
                arch,
                '        "Mistral5ForCausalLM",\n        "Mistral5ForConditionalGeneration",\n' + arch,
            )
        ],
    )
    add(
        "new-models",
        "pass-cleanup",
        "[Refactor] Share the pass registration helper in the fusion manager",
        "exception",
        "The existing pass is registered through the manager's add method without adding a pattern, model dependency or compile path. Cleanup of the retiring compiler pipeline warrants no migration reminder.",
        [
            (
                "vllm_ascend/compilation/graph_fusion_pass_manager.py",
                "self.passes.append(MulsAddFusionPass(config))",
                "self.add(MulsAddFusionPass(config))",
            )
        ],
    )

    stream_cond = "        if self.compilation_config.cudagraph_mode.has_full_cudagraphs():\n            self.update_stream = torch.npu.Stream()"
    add(
        "runtime-mode",
        "decode-only-stream",
        "[Performance] Limit allocation of the V2 graph update stream",
        "violation",
        "FULL_AND_PIECEWISE dispatches uniform decode to FULL. Restricting the stream to FULL_DECODE_ONLY leaves it None for that batch, failing the first assertion in ModelAclGraphManager.run_fullgraph. Allocate for every mode containing FULL.",
        [
            (
                runner,
                stream_cond,
                stream_cond.replace(".has_full_cudagraphs()", " == CUDAGraphMode.FULL_DECODE_ONLY"),
            )
        ],
    )
    guard = "if aclgraph_runtime_mode == CUDAGraphMode.NONE or aclgraph_runtime_mode != self.runtime_mode:"
    add(
        "runtime-mode",
        "mixed-wrapper",
        "[Refactor] Share graph entry lookup for non-eager batches",
        "violation",
        "A nested FULL wrapper can see PIECEWISE on mixed batches under FULL_AND_PIECEWISE. Checking only NONE lets it create or replay a FULL entry around eager attention. Preserve the runtime-mode mismatch bypass before graph lookup.",
        [(graph, guard, "if aclgraph_runtime_mode == CUDAGraphMode.NONE:")],
    )
    add(
        "runtime-mode",
        "descriptor-mode",
        "[Refactor] Express graph dispatch as a single mode comparison",
        "compliant",
        "ACLGraphWrapper rejects NONE at construction. A mismatch alone therefore sends out-of-range eager batches and differently nested wrappers to the runnable. Only an exact FULL or PIECEWISE match reaches capture and replay.",
        [(graph, guard, "if aclgraph_runtime_mode != self.runtime_mode:")],
    )
    full_flag = "is_full_capture = forward_context.cudagraph_runtime_mode == CUDAGraphMode.FULL"
    add(
        "runtime-mode",
        "capture-flag",
        "[Refactor] Read the dispatched mode before marking full capture",
        "compliant",
        "The resolved forward context contains the per-batch runtime mode. A mixed PIECEWISE capture leaves attention outside the FULL task path, while a uniform FULL capture still sets capturing before the parent call.",
        [
            (
                breakable,
                full_flag,
                "mode = forward_context.cudagraph_runtime_mode\n        is_full_capture = mode == CUDAGraphMode.FULL",
            )
        ],
    )

    query = "        query_start_loc = self.input_buffers.query_start_loc\n        async_copy_to_gpu(query_start_loc_np, out=query_start_loc)"
    add(
        "capture-invariants",
        "replace-buffer",
        "[Refactor] Allocate query boundaries from the scheduled batch",
        "violation",
        "On a non-adaptive FULL step, the captured consumers retain the original input_buffers.query_start_loc address. Returning a new H2D tensor changes only Python's local binding and leaves graph-visible boundaries stale. Copy into the persistent destination.",
        [
            (
                runner,
                query,
                "        query_start_loc = async_copy_to_gpu(query_start_loc_np, device=self.device)",
            )
        ],
    )
    mask = "        pre_tokens = self.sliding_window - 1 if self.sliding_window is not None else SWA_INT_MAX\n        return (\n            attn_metadata.attn_mask,"
    add(
        "capture-invariants",
        "dummy-mask",
        "[Performance] Elide the causal template for short FIA queries",
        "violation",
        "A FULL capture dummy can have max_query_len=1 while a later multi-token verification needs a causal mask. The new branch captures None and sparse_mode 0. The runtime provider only overrides those arguments for single-token decode, so a longer replay can attend to future tokens. Keep the general template at capture.",
        [
            (
                attn,
                mask,
                "        if self.sliding_window is None and attn_metadata.max_query_len == 1:\n            return None, 0, SWA_INT_MAX, SWA_INT_MAX\n"
                + mask,
            )
        ],
    )
    add(
        "capture-invariants",
        "stable-destination",
        "[Refactor] Submit query offsets directly into runner storage",
        "compliant",
        "The copy still targets the same persistent tensor before the local view is taken. Even if the CPU array and the number of requests change, the captured device address and dtype are preserved.",
        [
            (
                runner,
                query,
                "        async_copy_to_gpu(query_start_loc_np, out=self.input_buffers.query_start_loc)\n        query_start_loc = self.input_buffers.query_start_loc",
            )
        ],
    )
    select = "output[:num_tokens].copy_(torch.where(mask, output[:num_tokens], alternate[:num_tokens]))"
    add(
        "capture-invariants",
        "phase-selection",
        "[Refactor] Name the selected diffusion attention result",
        "exception",
        "Both fixed-mask FIA launches remain in the graph. Device-side torch.where reads the live per-token mask on replay and copy_ publishes to the original destination. Naming the temporary does not freeze a Python branch.",
        [
            (
                attn,
                select,
                "selected = torch.where(mask, output[:num_tokens], alternate[:num_tokens])\n                output[:num_tokens].copy_(selected)",
            )
        ],
    )

    lengths = '            "actual_seq_lengths_kv": metadata.seq_lens_list,'
    add(
        "replay-inputs",
        "kv-lengths",
        "[Performance] Reduce the metadata passed to each FIA task",
        "violation",
        "Two FULL batches with equal query widths can have KV lengths [4, 32] then [33, 5] after reordering. GraphUpdateTask.bind falls back to the captured actual_seq_lengths_kv when the provider omits it. FIA reads the wrong history extent. Supply the current list on every update.",
        [(attn, lengths + "\n", "")],
    )
    mask_tail = "        mask[:num_tokens].fill_(False)\n        mask[num_tokens:].fill_(True)"
    add(
        "replay-inputs",
        "live-tail",
        "[Performance] Update only active rows of the padding mask",
        "violation",
        "An eight-token replay leaves eight False entries. A six-token batch in the same eight-token bucket now keeps the last two False. EPLB and decoder replay consume that mask and treat padding as live. Rewrite the padded suffix within the dispatched extent.",
        [(runner, mask_tail, "        mask[:num_tokens].fill_(False)")],
    )
    add(
        "replay-inputs",
        "mask-range",
        "[Refactor] Fill the dispatched padding mask before marking live rows",
        "compliant",
        "The sliced mask spans exactly the dispatched bucket. Filling it first covers a shrunk batch's padded suffix and the prefix update marks only live rows. No stale validity bits survive the second replay.",
        [(runner, mask_tail, "        mask.fill_(True)\n        mask[:num_tokens].fill_(False)")],
    )
    add(
        "replay-inputs",
        "untouched-capacity",
        "[Performance] Skip an empty padding fill on exact-size batches",
        "exception",
        "The valid prefix is refreshed unconditionally. When live and padded counts match, no in-bucket tail exists. Storage above num_tokens_after_padding is outside the returned view and is refreshed before a larger bucket uses it.",
        [
            (
                runner,
                mask_tail,
                "        mask[:num_tokens].fill_(False)\n        if num_tokens < num_tokens_after_padding:\n            mask[num_tokens:].fill_(True)",
            )
        ],
    )
    pa_fields = (
        '            "context_lens": metadata.seq_lens,\n            "block_table": metadata.block_tables,'
    )
    add(
        "replay-inputs",
        "pa-order",
        "[Refactor] Resolve paged attention metadata together for replay",
        "compliant",
        "The provider still binds the current sequence tensor and current block table as a pair. A second step with requests swapped updates both operands before paged attention executes, including when the table allocation itself changes.",
        [
            (
                attn,
                "        return {\n" + pa_fields + "\n        }",
                "        return dict(context_lens=metadata.seq_lens, block_table=metadata.block_tables)",
            )
        ],
    )

    write = "    output.copy_(fn(*args))"
    add(
        "graph-breaks",
        "callback-output",
        "[Performance] Return the Mistral attention result directly",
        "violation",
        "The sparse MQA callback now returns a fresh tensor, but its caller ignores that return. The next captured o_proj reads the preallocated result with no write. Copy the eager result into the captured destination on every replay.",
        [(mistral, write, "    return fn(*args)")],
    )
    step_break = "@eager_break_during_capture\ndef step5_sparse_attention_forward("
    add(
        "graph-breaks",
        "kv-callback",
        "[Refactor] Rely on the Step5 custom op boundary during capture",
        "violation",
        "A registered custom op alone does not rerun Python inside a replayed segment. Removing the break skips Step5's per-step connector wait and save on the next PIECEWISE replay, allowing stale KV use. Keep the eager boundary around this stateful operation.",
        [
            (step, step_break, "def step5_sparse_attention_forward("),
            (step, "from vllm.compilation.breakable_cudagraph import eager_break_during_capture\n", ""),
        ],
    )
    add(
        "graph-breaks",
        "stable-result",
        "[Refactor] Separate attention evaluation from graph output publication",
        "compliant",
        "The decorated callback still executes for every replay and copies into the persistent result. Both NanoGDP and sparse MQA consumers see the updated storage, regardless of the temporary address returned by the eager function.",
        [(mistral, write, "    result = fn(*args)\n    output.copy_(result)")],
    )
    replay = "        super()._replay(entry, args, kwargs)"
    add(
        "graph-breaks",
        "superkernel-order",
        "[Performance] Replay optimized SuperKernel segments in a tight loop",
        "violation",
        "The even entries are graph replay methods. Iterating segments[::2] is appropriate for optimization but drops all intervening Python callbacks during execution. In a graph with eager attention the downstream segment reads stale output. Delegate replay of the complete ordered sequence.",
        [
            (
                breakable,
                replay,
                "        if get_ascend_config().ascend_compilation_config.enable_super_kernel:\n            for segment in entry.capture.segments[::2]:\n                segment()\n        else:\n    "
                + replay,
            )
        ],
    )
    add(
        "graph-breaks",
        "optimize-only",
        "[Refactor] Isolate the graph segments passed to SuperKernel optimization",
        "exception",
        "Only the optimization iterator excludes odd-index eager callbacks. The capture retains its complete segment list, and runtime still delegates to the parent replay implementation. No per-step connector or attention work is lost.",
        [
            (
                breakable,
                "            for replay in tqdm(\n                capture.segments[::2],",
                "            graph_replays = capture.segments[::2]\n            for replay in tqdm(\n                graph_replays,",
            )
        ],
    )

    wait = "        self.update_stream.wait_stream(torch.npu.current_stream())"
    add(
        "stream-order",
        "reversed-wait",
        "[Refactor] Order full-graph replay against asynchronous metadata updates",
        "violation",
        "Reversing the dependency only waits for earlier update work. The update stream can now patch the same handles while the previous graph is still using them on the execution stream. Queue the update-stream wait on the execution stream before submitting the next replay.",
        [(manager, wait, "        torch.npu.current_stream().wait_stream(self.update_stream)")],
    )
    pcp = "                    torch.npu.current_stream().wait_stream(self.capture_stream)"
    add(
        "stream-order",
        "draft-handoff",
        "[Performance] Overlap draft warmup with target capture completion",
        "violation",
        "For target-dependent AR with PCP, the draft warmup reuses global and local target length buffers. Reversing the wait lets the draft overwrite them while the capture stream is reading them. Restore the current-stream dependency on capture completion.",
        [(manager, pcp, "                    self.capture_stream.wait_stream(torch.npu.current_stream())")],
    )
    add(
        "stream-order",
        "event-ready",
        "[Refactor] Name the execution stream before the graph update handoff",
        "compliant",
        "The update stream still waits for work already submitted to the execution stream, then the replay waits on its recorded task events. Naming the stream does not insert a host barrier or reverse the dependency.",
        [
            (
                manager,
                wait,
                "        execution_stream = torch.npu.current_stream()\n        self.update_stream.wait_stream(execution_stream)",
            )
        ],
    )
    event = "        torch.npu.graph_task_update_end(update_stream)\n        self.event.record(update_stream)"
    add(
        "stream-order",
        "notify-before-patch",
        "[Performance] Signal replay as soon as attention update starts",
        "violation",
        "Each graph task waits for its own external event. Recording it before graph_task_update_end can release the consumer before the handle's new arguments are committed. Record on the update stream after the matching end.",
        [
            (
                tasks,
                event,
                "        self.event.record(update_stream)\n        torch.npu.graph_task_update_end(update_stream)",
            )
        ],
    )
    add(
        "stream-order",
        "pcp-scope",
        "[Refactor] Clarify when draft prefill needs the target stream",
        "exception",
        "A DFlash speculator or an inactive prefill manager cannot start the target-dependent PCP warmup. The wait remains conditional on both PCP and actual buffer reuse, so these disjoint paths need no extra synchronization.",
        [
            (
                manager,
                "                if pcp_manager is not None and self._draft_prefill_reuses_pcp_inputs():",
                "                shares_lengths = pcp_manager is not None and self._draft_prefill_reuses_pcp_inputs()\n                if shares_lengths:",
            )
        ],
    )

    skipped = """    if not forward_started:
        logger.warning("Static kernel compilation skipped operator collection. Running ordinary graph warmup.")
        forward_fn(CUDAGraphMode.NONE)"""
    add(
        "graph-recovery",
        "cached-collection",
        "[Performance] Skip graph warmup after restoring static kernels",
        "violation",
        "A static cache hit may return without invoking collect. Dropping the ordinary forward then skips worker-local initialization needed for capture, even though binaries are present. Run the prepared eager forward exactly when collection never started.",
        [
            (
                static,
                skipped,
                '    if not forward_started:\n        logger.info("Static kernel artifacts restored from cache.")',
            )
        ],
    )
    dummy = "runner._dummy_run(desc.num_tokens, uniform_decode=True, skip_eplb=True)"
    add(
        "graph-recovery",
        "dummy-slots",
        "[Refactor] Use real state slots when probing recaptured decode graphs",
        "violation",
        "During coordinated recovery, healthy DP prefix entries still occupy ring pages. valid_dummy_state_slots=True permits the dummy forward to update those live pages. Keep dummy verification on non-writing slots so the first real replay sees preserved KV.",
        [(retry, dummy, dummy[:-1] + ", valid_dummy_state_slots=True)")],
    )
    add(
        "graph-recovery",
        "draft-pool",
        "[Refactor] Refresh only the target graph pool after worker retry",
        "violation",
        "The release path retires target and speculator graphs. A DFlash query manager still references the retired pool if omitted from renewal and can fail during draft recapture. Assign the fresh pool to each actual draft manager before recapturing.",
        [
            (
                retry,
                "    for spec_gm in _iter_speculator_graph_managers(runner):\n        spec_gm.pool = pool\n",
                "",
            )
        ],
    )
    add(
        "graph-recovery",
        "launch-on-miss",
        "[Refactor] Return immediately when static collection has run the forward",
        "compliant",
        "A cold collection already invoked the eager forward. A warm hit without collection still executes it once and initializes worker state before capture. The early return distinguishes these paths by observed execution.",
        [
            (
                static,
                skipped,
                '    if forward_started:\n        return\n    logger.warning("Running ordinary warmup after static kernel cache reuse.")\n    forward_fn(CUDAGraphMode.NONE)',
            )
        ],
    )
    add(
        "graph-recovery",
        "inactive-draft",
        "[Refactor] Distinguish dormant draft plans in recovery validation",
        "exception",
        "A draft manager can have descriptors without ever capturing them. The saved pre-release flag determines whether validation is required. Dormant managers need no fabricated graphs, while every previously captured plan is still checked.",
        [
            (
                retry,
                "                if not was_captured:\n                    continue",
                '                if not was_captured:\n                    logger.debug("Skipping validation of an inactive draft plan with %d entries", len(plan))\n                    continue',
            )
        ],
    )

    snapshot = "            self.num_computed_tokens_event.record()"
    add(
        "async-scheduling",
        "producer-wait",
        "[Refactor] Finalize the speculative length snapshot at submission",
        "violation",
        "In async speculative decode the copy is deliberately nonblocking. Synchronizing its event at the producer stalls submission even when the next request does not consume the snapshot. Keep the existing wait in _update_seq_lens_cpu.",
        [(runner, snapshot, snapshot + "\n        self._sync_num_computed_tokens()")],
    )
    count = "        num_reqs = len(req_ids)\n\n        # The batch state already assembled"
    add(
        "async-scheduling",
        "device-cardinality",
        "[Refactor] Use the uploaded row map for request counting",
        "violation",
        "idx_mapping is freshly uploaded to the NPU and contains live request indices. Counting entries on device and calling item() blocks the host on every step, including graph decode. len(req_ids) or the CPU shape already gives the count.",
        [(runner, count, count.replace("len(req_ids)", "int((idx_mapping >= 0).sum().item())"))],
    )
    add(
        "async-scheduling",
        "cpu-shape",
        "[Refactor] Derive active batch size from the host index map",
        "compliant",
        "idx_mapping_np is assembled in request order before its asynchronous upload. Reading its shape requires no device result and leaves the outstanding transfer overlapped with CPU work.",
        [(runner, count, count.replace("len(req_ids)", "idx_mapping_np.shape[0]"))],
    )
    consume = """            # Blocks CPU submission until D2H completes; may stall the async pipeline.
            self._sync_num_computed_tokens()
            cached_req_ids = scheduler_output.scheduled_cached_reqs.req_ids
            if cached_req_ids:"""
    add(
        "async-scheduling",
        "first-reader",
        "[Performance] Wait for speculative lengths only for cached requests",
        "exception",
        "Only cached rows read the rejection-corrected snapshot. For a newly admitted batch there is no host reader. For cached requests the existing event is still synchronized before numpy() and indexing, so this necessary consumer wait is safe.",
        [
            (
                runner,
                consume,
                "            cached_req_ids = scheduler_output.scheduled_cached_reqs.req_ids\n            if cached_req_ids:\n                self._sync_num_computed_tokens()",
            )
        ],
    )

    log = '            logger.info_once("ACL graph replay is active for the V2 target model (logged once).")'
    add(
        "hot-path",
        "replay-inventory",
        "[Misc] Include captured token sizes in the graph activation message",
        "violation",
        "Python evaluates the sorted set of all captured sizes on every FULL replay before info_once can suppress duplicate messages. This adds O(number of buckets) host work to ordinary decode. Derive it once at the end of capture.",
        [
            (
                manager,
                log,
                '            logger.info_once("ACL graph replay active for token sizes %s", sorted({d.num_tokens for d in self.graphs}))',
            )
        ],
    )
    add(
        "hot-path",
        "capture-inventory",
        "[Misc] Report the available FULL graph shapes after capture",
        "compliant",
        "The descriptor inventory is built when capture finishes, including after recapture. Neither normal decode nor the disabled graph path traverses the graph dictionary to prepare a suppressed message.",
        [
            (
                manager,
                "                # Draft warmup can overwrite global and rank-local lengths still in use on the target stream.",
                '                logger.debug("Captured FULL token sizes %s", sorted({d.num_tokens for d in self.graphs}))\n                # Draft warmup can overwrite global and rank-local lengths still in use on the target stream.',
            )
        ],
    )
    prep = "            if prepare_engram is not None and has_pending_engram:"
    dp = "num_tokens_across_dp=torch.full([self.model_runner.dp_size], num_tokens),"
    add(
        "hot-path",
        "eager-dp-vector",
        "[Refactor] Prepare the DP token vector at graph replay entry",
        "violation",
        "Hoisting torch.full out of the pending-Engram branch allocates and fills a CPU tensor on every ordinary FULL decode, even when there is no Engram hook. Keep construction inside the only branch that consumes it.",
        [
            (
                manager,
                prep,
                "            tokens_per_rank = torch.full([self.model_runner.dp_size], num_tokens)\n" + prep,
            ),
            (manager, dp, "num_tokens_across_dp=tokens_per_rank,"),
        ],
    )

    projection = "            k_nope, v = kv_nope.split([self.qk_nope_head_dim, self.v_head_dim], dim=-1)"
    attention_call = """            chunk_out, chunk_lse = torch_npu.npu_fused_infer_attention_score(
                query, key.contiguous(), v.contiguous(), **common_kwargs
            )"""
    add(
        "peak-memory",
        "saved-kv",
        "[Refactor] Retain projected history chunks for MLA diagnostics",
        "violation",
        "The debugging list keeps every projected history tensor alive until prefill exits. At 4096 rows, 32 heads, 256 BF16 channels this retains 64 MiB per chunk across the next projections and FP32 attention outputs. Accumulate the byte count without retaining the tensors.",
        [
            (
                mla,
                "        has_context = False\n\n        if self.head_padding",
                "        has_context = False\n        projected_chunks = []\n\n        if self.head_padding",
            ),
            (mla, projection, projection + "\n            projected_chunks.append(kv_nope)"),
            (
                mla,
                "        if not has_context:\n            return current_attn_result",
                '        logger.debug("Projected MLA history bytes %d", sum(t.numel() * t.element_size() for t in projected_chunks))\n        if not has_context:\n            return current_attn_result',
            ),
        ],
    )
    add(
        "peak-memory",
        "release-views",
        "[Performance] Release chunk projection views before MLA output expansion",
        "compliant",
        "After the FIA call the projection and its split views are no longer consumed. Dropping kv_nope, k_nope, key and v together removes the local storage aliases before chunk_out is cast to FP32 or the next projection is allocated. Subsequent merges retain their own outputs.",
        [(mla, attention_call, attention_call + "\n            del kv_nope, k_nope, key, v")],
    )
    add(
        "peak-memory",
        "key-views",
        "[Refactor] Name contiguous MLA inputs at the attention boundary",
        "exception",
        "The contiguous K/V copies are already required by the existing call. Their new local references are released immediately afterward, before the FP32 output materialization. The explicit names do not extend the peak-live interval into another large allocation.",
        [
            (
                mla,
                attention_call,
                """            dense_key, dense_value = key.contiguous(), v.contiguous()
            chunk_out, chunk_lse = torch_npu.npu_fused_infer_attention_score(
                query, dense_key, dense_value, **common_kwargs
            )
            del dense_key, dense_value""",
            )
        ],
    )

    wk = "        workspace_key: str | tuple = _FIA_WORKSPACE_KEY"
    add(
        "resource-sharing",
        "layer-workspace",
        "[Refactor] Scope FIA graph workspace keys to attention layers",
        "violation",
        "Ordinary homogeneous FULL layers can share one capture workspace. Adding the unique layer name requests one per layer. For 32 layers with W bytes each that is 31W additional live bytes in the bucket, competing with KV cache. Separate only incompatible shapes or mask modes.",
        [(attn, wk, wk.replace("= _FIA_WORKSPACE_KEY", "= (_FIA_WORKSPACE_KEY, self._layer_name)"))],
    )
    add(
        "resource-sharing",
        "head-shape",
        "[Refactor] Key paged graph scratch by attention geometry",
        "compliant",
        "The paged-attention key distinguishes head geometry without including layer identity. Identical layers still reuse a single resource for this capture. Distinct query head counts can require different workspace sizes.",
        [
            (
                attn,
                "            _PA_WORKSPACE_KEY,\n            lambda:",
                "            (_PA_WORKSPACE_KEY, self.num_heads, self.num_kv_heads, self.head_size),\n            lambda:",
            )
        ],
    )
    add(
        "resource-sharing",
        "diffusion-layout",
        "[Refactor] Identify diffusion scratch by the captured tensor layouts",
        "exception",
        "A diffusion graph captures both mask modes and heterogeneous head shapes. Separate scratch for these incompatible calls is justified. The key still depends on geometry and mask semantics, so equal layers reuse storage.",
        [
            (
                attn,
                "                tuple(query.shape),\n                tuple(key.shape),\n                tuple(value.shape),",
                "                tuple(t.shape for t in (query, key, value)),",
            )
        ],
    )

    cache = '"disable_static_kernel_compile_cache": envs.VLLM_DISABLE_COMPILE_CACHE,'
    add(
        "startup-cost",
        "force-rebuild",
        "[Refactor] Rebuild static kernels for every worker launch",
        "violation",
        "For a normal warm restart with VLLM_DISABLE_COMPILE_CACHE false, every selected static warmup now bypasses the artifact cache. This repeats cold compilation and installation work across descriptor sizes. Honor the existing cache policy and measure cold and cached startup separately.",
        [
            (static, cache, '"disable_static_kernel_compile_cache": True,'),
            (static, "from vllm import envs\n", ""),
        ],
    )
    compile_call = "    compile_static_kernel(collect, config=options)"
    add(
        "startup-cost",
        "prime-and-collect",
        "[Performance] Prime device execution before static operator collection",
        "violation",
        "A cold compile already invokes collect, and a warm hit already falls back to ordinary warmup. The unconditional priming call adds a full forward per selected descriptor to both startup paths without affecting replay. Remove it unless a distinct initialization requirement is demonstrated.",
        [(static, compile_call, "    forward_fn(CUDAGraphMode.NONE)\n" + compile_call)],
    )
    add(
        "startup-cost",
        "observe-collection",
        "[Misc] Distinguish graph warmup with and without operator collection",
        "compliant",
        "The collection flag is observed after the existing compile call. The diagnostic adds no new warmup, capture or installation. Cache hits still pay just the required worker-local forward if collection did not run.",
        [
            (
                static,
                compile_call,
                compile_call
                + '\n    logger.debug("Static graph warmup collected operators=%s", forward_started)',
            )
        ],
    )

    resolve = "        resolved_tasks = graph.resolve_tasks(ContextSource(attn_metadata))"
    add(
        "replay-cost",
        "python-only",
        "[Performance] Reduce decode latency by timing attention parameter binding",
        "violation",
        "The host timer ends before the update-stream wait, device replay and parameter application. This interval can overlap previously queued NPU work under async scheduling. It cannot establish a decoding speedup. Request matched request-level latency or throughput measurements, preserving overlap.",
        [
            (manager, "from typing import Any", "from time import perf_counter\nfrom typing import Any"),
            (
                manager,
                resolve,
                "        start = perf_counter()\n"
                + resolve
                + '\n        logger.debug("Graph replay latency %.3f ms", (perf_counter() - start) * 1000)',
            ),
        ],
        body="Use the measured replay duration as the decode latency improvement metric for asynchronous serving.",
    )
    add(
        "replay-cost",
        "scope-label",
        "[Misc] Label host-side attention task binding in profiler traces",
        "compliant",
        "The range is explicitly scoped to CPU-side task binding and preserves asynchronous execution. It makes no end-to-end speedup claim, and the PR distinguishes this span from the request latency measurement.",
        [
            (
                manager,
                resolve,
                '        with torch.profiler.record_function("aclgraph.resolve_attention_tasks"):\n    '
                + resolve,
            )
        ],
        body="Use this range to locate host work within a larger trace. Measure request latency separately with the same batch mix, concurrency and async scheduler settings.",
    )

    stat = "    enable_static_kernel: bool = False\n    enable_super_kernel: bool = False"
    setup = "    # Update compilation mode in some cases\n    enforce_eager:"
    add(
        "upstream-config",
        "parallel-switch",
        "[Feature] Expose Breakable graph selection in Ascend compilation settings",
        "violation",
        "The pinned vLLM CompilationConfig already owns use_breakable_cudagraph and its explicit value wins in is_breakable_cudagraph_enabled. A second Ascend switch can silently overwrite that choice. Reuse the standard option and keep one precedence rule.",
        [
            (config, stat, stat + "\n    use_breakable_graph: bool | None = None"),
            (
                platform,
                setup,
                "    if ascend_compilation_config.use_breakable_graph is not None:\n        compilation_config.use_breakable_cudagraph = ascend_compilation_config.use_breakable_graph\n\n"
                + setup,
            ),
        ],
    )
    caps = """    if compilation_config.max_cudagraph_capture_size is not None:
        return None
    if compilation_config.cudagraph_capture_sizes is not None:
        return None"""
    add(
        "upstream-config",
        "respect-caps",
        "[Refactor] Group explicit vLLM capture limits in the Ascend default resolver",
        "compliant",
        "Either an explicit max_cudagraph_capture_size or a size list prevents the platform default from overriding the user. Existing prefill and decode overrides retain their own checks. No duplicate configuration channel is introduced.",
        [
            (
                platform,
                caps,
                "    if (\n        compilation_config.max_cudagraph_capture_size is not None\n        or compilation_config.cudagraph_capture_sizes is not None\n    ):\n        return None",
            )
        ],
    )
    add(
        "upstream-config",
        "ascend-only",
        "[Refactor] Explain the SuperKernel dependency during config validation",
        "exception",
        "SuperKernel optimization and its dependency on Ascend static kernel generation are vendor-specific. A diagnostic naming the existing Ascend keys does not duplicate an upstream graph setting.",
        [
            (
                config,
                'assert self.enable_static_kernel, "Super kernel generation requires static kernel to be enabled."',
                'assert self.enable_static_kernel, "Set enable_static_kernel=true or disable enable_super_kernel."',
            )
        ],
    )

    pp = 'raise RuntimeError("Static kernel compilation during graph warmup requires PP=1")'
    add(
        "defaults-and-fallbacks",
        "opaque-pp",
        "[Refactor] Unify static compilation startup errors",
        "violation",
        "For capture-time static kernels with pipeline_parallel_size=2 the new error hides the exact restriction and offers no working setup. Explain PP=1 and suggest disabling static kernels or using one pipeline stage.",
        [(static, pp, 'raise RuntimeError("Graph initialization failed")')],
    )
    add(
        "defaults-and-fallbacks",
        "pp-guidance",
        "[BugFix] Give pipeline users a working graph warmup configuration",
        "compliant",
        "The early error still identifies the unsupported capture-time static kernel combination and tells users to select PP=1 or turn off static kernels. It changes neither graph selection nor default execution.",
        [
            (
                static,
                pp,
                'raise RuntimeError(\n                "Static kernels during graph warmup require PP=1. Use --pipeline-parallel-size 1 "\n                "or disable enable_static_kernel and enable_super_kernel."\n            )',
            )
        ],
    )
    mode = '    if enforce_eager:\n        logger.info("Compilation disabled, using eager mode by default")'
    add(
        "defaults-and-fallbacks",
        "eager-under-dp",
        "[Refactor] Simplify graph initialization on data-parallel workers",
        "violation",
        "Ordinary supported DP=2 serving now forces the model and graph mode to eager even for graph-capable hardware, with no explanation or opt-out. This removes captured decode from every such deployment. Preserve the configured graph path except for documented incompatible cases.",
        [
            (
                platform,
                mode,
                "    if vllm_config.parallel_config.data_parallel_size > 1:\n        model_config.enforce_eager = True\n        compilation_config.cudagraph_mode = CUDAGraphMode.NONE\n\n"
                + mode,
            )
        ],
    )

    dflash = "vllm_ascend/worker/v2/spec_decode/dflash/aclgraph.py"
    warmup = (
        s.read(manager)
        .split("    def _warmup_for_capture", 1)[1]
        .split("    def init_breakable_cg_runner", 1)[0]
    )
    cap = "    def capture(\n        self,\n        forward_fn: Callable,"
    add(
        "graph-hooks",
        "draft-copy",
        "[Refactor] Give DFlash a dedicated graph warmup hook",
        "violation",
        "DFlashAclGraphManager already inherits AscendGraphManagerMixin. The pinned CudaGraphManager.capture calls its _warmup_for_capture with the prepared forward and rebuilds consumed metadata. The new identical override duplicates static and HiSparse branches without changing inputs or timing. Remove it.",
        [
            (
                dflash,
                "from vllm_ascend.attention.fa_v1 import AscendFlashAttentionBackend",
                "from vllm_ascend.ascend_config import get_ascend_config\nfrom vllm_ascend.attention.fa_v1 import AscendFlashAttentionBackend\nfrom vllm_ascend.compilation.static_kernel import prepare_static_kernels",
            ),
            (dflash, cap, "    def _warmup_for_capture" + warmup + cap),
        ],
    )
    needs = "        return prefill.needs_capture()"
    add(
        "graph-hooks",
        "private-plan",
        "[Refactor] Determine draft capture work from the descriptor map",
        "violation",
        "The pinned manager's needs_capture already exposes whether its capture plan contains entries. Reading _capture_descs and reproducing that predicate at the target handoff adds a dependency on private plan representation. Use the public hook.",
        [(manager, needs, "        return len(prefill._capture_descs) > 0")],
    )
    ordinary = "        if not config.enable_static_kernel or config.enable_npugraph_ex:\n            forward_fn(CUDAGraphMode.NONE)\n            return\n\n        prepare_static_kernels(forward_fn, config)"
    add(
        "graph-hooks",
        "existing-warmup",
        "[Refactor] Put capture-time static collection first in the shared warmup hook",
        "compliant",
        "The shared hook still receives the prepared callable from upstream for target and draft. It uses the static collector only on the dedicated path and one eager invocation otherwise. Upstream remains responsible for rebuilding capture inputs.",
        [
            (
                manager,
                ordinary,
                "        if config.enable_static_kernel and not config.enable_npugraph_ex:\n            prepare_static_kernels(forward_fn, config)\n        else:\n            forward_fn(CUDAGraphMode.NONE)",
            )
        ],
    )

    capture_end = "        if not profile_only:\n            self._zero_null_block()\n        return size"
    add(
        "ownership",
        "runner-graph-map",
        "[Refactor] Retain graph descriptors for model runner diagnostics",
        "violation",
        "NPUModelRunner now snapshots the graph manager's keys into its own state. release_graphs clears the live map during sleep or recovery, leaving stale runner diagnostics until the next successful capture. Query the manager when logging or report from the manager directly.",
        [
            (
                runner,
                capture_end,
                "        if not profile_only:\n            self._zero_null_block()\n            self._captured_graph_keys = tuple(self.cudagraph_manager.graphs)\n        return size",
            ),
            (
                runner,
                "        self.model_state.kvpp_is_dummy_run = dummy_run or is_profile",
                '        logger.debug("Captured model graphs %s", getattr(self, "_captured_graph_keys", ()))\n        self.model_state.kvpp_is_dummy_run = dummy_run or is_profile',
            ),
        ],
    )
    add(
        "ownership",
        "manager-report",
        "[Misc] Report graph inventory from the target capture owner",
        "compliant",
        "The graph manager reads its own live inventory directly after parent capture. The runner stores no parallel key list or lifecycle flag that could diverge after a graph release.",
        [
            (
                manager,
                "                # Draft warmup can overwrite global and rank-local lengths still in use on the target stream.",
                '                logger.debug("Target capture produced %d FULL graphs", len(self.graphs))\n                # Draft warmup can overwrite global and rank-local lengths still in use on the target stream.',
            )
        ],
    )
    add(
        "ownership",
        "backend-mask",
        "[Refactor] Keep the maskless replay policy with FIA metadata",
        "compliant",
        "The backend provider identifies actual single-token decode without a sliding window and returns both mask arguments together. Neither the runner nor graph lifecycle code needs to know FIA-specific sparse mode semantics.",
        [
            (
                attn,
                '        if self.sliding_window is None and getattr(metadata, "max_query_len", 0) == 1:',
                '        single_token = getattr(metadata, "max_query_len", 0) == 1\n        if self.sliding_window is None and single_token:',
            )
        ],
    )

    forward = "            return self.original_model(*args, **kwargs)"
    add(
        "simplicity",
        "forward-helper",
        "[Refactor] Isolate graph model invocation behind a method",
        "violation",
        "The only caller delegates exactly the same args and kwargs and retains all real context setup and cleanup. Removing _invoke_model changes no behavior. Call original_model directly within the existing try/finally.",
        [
            (manager, forward, "            return self._invoke_model(*args, **kwargs)"),
            (
                manager,
                "    def get_original_model(self):",
                "    def _invoke_model(self, *args, **kwargs):\n        return self.original_model(*args, **kwargs)\n\n    def get_original_model(self):",
            ),
        ],
    )
    add(
        "simplicity",
        "derive-state",
        "[Refactor] Derive the graph update branch directly from captured tasks",
        "compliant",
        "The decision still reads the graph's own task list at the time of replay. There is no extra cache to invalidate when the descriptor is recaptured, and the existing manager retains ordering and metadata handling.",
        [
            (
                manager,
                "            if self.graphs[desc].tasks:\n                result = self._updatable_graph_replay(desc, attn_metadata)\n            else:\n                result = super().run_fullgraph(desc)",
                "            result = (\n                self._updatable_graph_replay(desc, attn_metadata)\n                if self.graphs[desc].tasks\n                else super().run_fullgraph(desc)\n            )",
            )
        ],
    )
    add(
        "simplicity",
        "fresh-pool",
        "[Refactor] Centralize renewal of graph pool references",
        "exception",
        "The helper updates two independent weak registries after resetting the global pool and snapshots their contents before iteration. It enforces a shared lifetime constraint across both wrapper types, so it does more than forward a single call.",
        [
            (
                retry,
                """    for wrapper in list(acl_graph._acl_graph_wrappers):
        wrapper.graph_pool = pool
    # Breakable wrappers use a separate registry from ACLGraphWrapper.
    for wrapper in list(BreakableACLGraphWrapper._all_instances):
        wrapper.graph_pool = pool""",
                """    def update_wrappers(registry):
        for wrapper in list(registry):
            wrapper.graph_pool = pool

    update_wrappers(acl_graph._acl_graph_wrappers)
    update_wrappers(BreakableACLGraphWrapper._all_instances)""",
            )
        ],
    )

    fixture = "def test_eager_fallback_cannot_pass_decode_replay_validation(recovery):"
    add(
        "replay-tests",
        "repeat-eager",
        "[Test] Cover an eager dummy run after recovering a worker",
        "violation",
        "The neighboring test already disables the dummy replay callback and expects the same did-not-replay error, plus cleanup. A second request label changes no production behavior. Drop the duplicate test.",
        [
            (
                tests,
                fixture,
                """def test_recovered_worker_requires_a_real_replay(recovery):
    api, worker, _ = recovery
    worker.model_runner._dummy_run.side_effect = None
    with pytest.raises(RuntimeError, match="did not replay"):
        api["recover_acl_graphs"](worker, "retry")


"""
                + fixture,
            )
        ],
    )
    add(
        "replay-tests",
        "partial-replay",
        "[Test] Detect one missing graph in an otherwise successful retry",
        "compliant",
        "The existing test models no replays. A new partial case records only one of the two descriptors, detecting an erroneous any-success check that leaves an unverified bucket available for the next real request. Both failures must clear the recovery tracker.",
        [
            (
                tests,
                fixture,
                '@pytest.mark.parametrize("partial", [False, True])\ndef test_eager_fallback_cannot_pass_decode_replay_validation(recovery, partial):',
            ),
            (
                tests,
                "    worker.model_runner._dummy_run.side_effect = None",
                "    dummy = worker.model_runner._dummy_run\n    replay = dummy.side_effect\n    dummy.side_effect = (lambda n, **kw: replay(n, **kw) if n == 8 else None) if partial else None",
            ),
        ],
    )
    add(
        "replay-tests",
        "retired-breakable-pool",
        "[Test] Check Breakable pool renewal alongside draft graph recovery",
        "compliant",
        "The existing test covers the target and draft managers but supplies an empty Breakable registry. A wrapper left on the retired pool can fail its first recapture even when both managers are correct. Supply a wrapper and verify its actual pool identity in the same test.",
        [
            (
                tests,
                "    pool_ns = load_definitions(",
                "    breakable = NS(graph_pool=old_pool)\n    pool_ns = load_definitions(",
            ),
            (
                tests,
                "        BreakableACLGraphWrapper=NS(_all_instances=[]),",
                "        BreakableACLGraphWrapper=NS(_all_instances=[breakable]),",
            ),
            (
                tests,
                "    assert draft_gm.pool is new_pool",
                "    assert breakable.graph_pool is new_pool\n    assert draft_gm.pool is new_pool",
            ),
        ],
    )
