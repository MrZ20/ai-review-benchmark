"""Speculative proposal, verification, target KV reuse and acceptance fixtures."""


def build(s):
    base = "vllm_ascend/worker/v2/spec_decode/"
    ar = base + "target_dependent_ar/speculator.py"
    ar_graph = base + "target_dependent_ar/aclgraph.py"
    flash = base + "dflash/speculator.py"
    graph = base + "dflash/aclgraph.py"
    spark = base + "dspark/speculator.py"
    fly = base + "dfly/speculator.py"
    adapter = base + "dfly/target_reuse.py"
    builder = base + "dfly/attention_metadata.py"
    runner = "vllm_ascend/worker/v2/model_runner.py"
    sampling_test = "tests/ut/worker/v2/test_lmhead_tp_utils.py"
    one = "tests/e2e/pull_request/one_card/model_runner_v2/"
    qwen = one + "test_qwen3_8b_dflash.py"
    llama = one + "test_llama3_1_8b_eagle.py"
    main = ".github/workflows/configs/main2main_tests.json"

    def add(rule, *args, **kwargs):
        s.add("L2-speculative-decoding#" + rule, *args, **kwargs)

    prep = 'prepare_kwargs: dict[str, Any] = {"prepare_forward": prepare_forward}'
    add(
        "pinned-upstream",
        "precompute",
        "[Refactor] Pass the DFlash context callback to capture by name",
        "violation",
        "At the pinned vLLM cd32c411e0, DFlashSpeculator.capture supplies prepare_forward and DFlashCudaGraphManager.capture requires it with two arguments. Sending precompute_context_kv instead raises TypeError before capture. Forward the supplied prepare_forward unchanged.",
        [(graph, prep, 'prepare_kwargs: dict[str, Any] = {"precompute_context_kv": precompute_context_kv}')],
        body="Align the NPU manager with the context KV preparation entry point used in DFlash.",
    )
    add(
        "pinned-upstream",
        "explicit-forward",
        "[Refactor] Forward DFlash capture preparation directly",
        "compliant",
        "At cd32c411e0 the capture caller passes prepare_forward by keyword and the parent invokes it with the request count and metadata. The direct keyword preserves both arguments and the public wrapper signature. This does not establish support for a legacy parent.",
        [
            (graph, "        " + prep + "\n", ""),
            (graph, "**prepare_kwargs,", "prepare_forward=prepare_forward,"),
        ],
        body="Target the vLLM main revision in .github/vllm-main-verified.commit. Keep the public wrapper unchanged while removing the temporary dictionary.",
    )
    decode = "            seq_lens_cpu_upper_bound,\n            num_speculative_steps,\n        )"
    add(
        "pinned-upstream",
        "legacy-steps",
        "[Refactor] Use the configured depth for draft AR decode",
        "violation",
        "On cd32c411e0 the inherited autoregressive.speculator._multi_step_decode requires num_speculative_steps. PIECEWISE and eager proposals now omit a required argument, failing before position or slot preparation. Pass the current proposal depth.",
        [(ar, decode, "            seq_lens_cpu_upper_bound,\n        )")],
    )
    add(
        "pinned-upstream",
        "keyword-depth",
        "[Refactor] Label the dynamic AR decode depth at the parent call",
        "compliant",
        "The inherited vLLM cd32c411e0 autoregressive hook exposes num_speculative_steps as a regular named parameter and uses it for the loop bound. The Ascend call passes the proposal value, leaving the separate FULL path intact.",
        [
            (
                ar,
                decode,
                decode.replace("num_speculative_steps,", "num_speculative_steps=num_speculative_steps,"),
            )
        ],
        body="This targets the pinned main autoregressive hook. No separate runtime result for release builds is claimed.",
    )

    skip = "                mm_inputs,\n                skip_sample,\n            )"
    add(
        "upstream-hook-reuse",
        "sample-k-zero",
        "[Refactor] Use parent defaults for draft prefill sampling",
        "violation",
        "The pinned TargetDependentARSpeculator.propose passes skip_sample=True for zero requested drafts so prefill still updates KV. Omitting the argument switches the parent _prefill default to False and writes drafts for a skipped request. Preserve the flag.",
        [(ar, skip, "                mm_inputs,\n            )")],
    )
    add(
        "upstream-hook-reuse",
        "pass-skip",
        "[Refactor] Make the KV-only prefill flag explicit",
        "compliant",
        "On cd32c411e0 _prefill accepts skip_sample by name. The Ascend metadata filter and scoped LM-head capacity still run before the parent. The inherited prefill can update KV and then skip sampling when K is zero.",
        [(ar, skip, skip.replace("skip_sample,", "skip_sample=skip_sample,"))],
    )
    add(
        "upstream-hook-reuse",
        "config-alias",
        "[Performance] Share the target configuration during draft loading",
        "violation",
        "loading_config.parallel_config is overwritten before the upstream loader runs. Without the shallow copy this mutates the shared target object, and the finally assignment restores only an alias. Preserve an isolated copy so a PP target keeps its original parallel state on success and failure.",
        [(ar, "loading_config = copy(target_config)", "loading_config = target_config")],
    )
    add(
        "upstream-hook-reuse",
        "cleanup",
        "[Refactor] Restore the target config immediately after weight loading",
        "violation",
        "The inherited loader can raise from model construction or weight loading. Restoring only on normal return leaves self.vllm_config bound to draft parallel settings after failure. Keep the original finally around the parent operation.",
        [
            (
                ar,
                """        try:
            # Upstream passes the draft ModelConfig separately to the loader,
            # so the active VllmConfig can still identify the target runner.
            with mrv2_draft_routing_context(self.draft_vllm_config):
                draft_model = super().load_draft_model(
                    target_model,
                    target_attn_layer_names,
                )
        finally:
            self.vllm_config = target_config""",
                """        with mrv2_draft_routing_context(self.draft_vllm_config):
            draft_model = super().load_draft_model(target_model, target_attn_layer_names)
        self.vllm_config = target_config""",
            )
        ],
    )
    add(
        "upstream-hook-reuse",
        "attention-view",
        "[Refactor] Separate upstream attention settings from the draft view",
        "compliant",
        "super().attn_vllm_config is resolved once along the existing MRO. Only the shallow copy receives the isolated draft parallel configuration. Upstream attention settings and the target instance survive unchanged.",
        [
            (
                ar,
                "attn_config = copy(super().attn_vllm_config)",
                "source = super().attn_vllm_config\n        attn_config = copy(source)",
            )
        ],
    )

    seqs = "seq_lens_cpu, _ = prepare_draft_fia_lengths(self, num_reqs, num_reqs_padded)\n        return seq_lens_cpu"
    add(
        "unnecessary-mechanism",
        "prepare-local",
        "[Refactor] Build DSpark host lengths at the DCP boundary",
        "violation",
        "The shared FIA helper already copies rejection-adjusted lengths, zeroes padding and reuses a proposal cache. This second implementation duplicates preparation and repeats the device-to-host copy on cache hits. Call the shared helper after the existing backend check.",
        [
            (
                spark,
                seqs,
                """lengths = torch.zeros(num_reqs_padded, dtype=torch.int32, device="cpu")
        lengths[:num_reqs].copy_(self.input_buffers.seq_lens[:num_reqs])
        return lengths""",
            )
        ],
    )
    add(
        "unnecessary-mechanism",
        "empty-proposal",
        "[Performance] Skip DFlash query setup when no drafts are requested",
        "violation",
        "The pinned DFlash.propose already separates context storage from query generation for K=0. Returning from the Ascend adapter skips _store_hidden_states and _precompute_context_kv, leaving stale draft context for the next step. Remove the local zero-depth path.",
        [
            (
                flash,
                "        sync_state = dp_sync_state",
                """        if num_speculative_tokens == 0:
            return self.draft_tokens[: input_batch.num_reqs].fill_(-1)
        sync_state = dp_sync_state""",
            )
        ],
    )
    add(
        "unnecessary-mechanism",
        "one-provider",
        "[Refactor] Read the host tensor from shared DSpark length preparation",
        "compliant",
        "The existing backend gate still avoids work for device-length consumers. The only remaining preparation is the shared uncapped path, whose first result is the padded host tensor and whose second result is unused for DSpark.",
        [(spark, seqs, "return prepare_draft_fia_lengths(self, num_reqs, num_reqs_padded)[0]")],
    )
    stride = "        *args,\n        block_stride=block_stride,\n        **kwargs,"
    add(
        "unnecessary-mechanism",
        "physical-stride",
        "[Refactor] Document the physical block stride at the DFlash kernel boundary",
        "exception",
        "This adapter has a concrete role. Pinned DFlash.propose supplies the group block stride while the Ascend Triton launcher keeps it keyword-only after CP arguments. The physical stride can exceed logical block size. The patch keeps the explicit conversion and common input preparation.",
        [
            (
                flash,
                stride,
                stride.replace(
                    "        block_stride=",
                    "        # Physical slots between manager blocks can exceed block_size.\n        block_stride=",
                ),
            ),
            (flash, "    # Upstream main passes block_stride between block_size and cp_rank.\n", ""),
        ],
    )

    decision = "if input_batch.num_draft_tokens == 0 or self.rejection_sampler is None:"
    add(
        "cross-layer-ownership",
        "greedy-verification",
        "[Performance] Route greedy drafts through the target sampler",
        "violation",
        "An absent draft-logit cache is normal for greedy proposals. Those rows still require verifier token comparison and per-request rejection counts. Sending them to the ordinary sampler drops that contract. Use the existing draft-token and verifier dispatch.",
        [
            (
                runner,
                decision,
                """if (
            input_batch.num_draft_tokens == 0
            or self.rejection_sampler is None
            or self.speculator.draft_logits is None
        ):""",
            )
        ],
    )
    add(
        "cross-layer-ownership",
        "structured",
        "[Refactor] Route grammar-constrained logits through standard sampling",
        "violation",
        "The bitmask is applied before dispatch. A structured request can still carry proposed tokens needing verification. Treating grammar presence as sampler eligibility bypasses the rejection sampler and leaves token counts uncorrected. Preserve the existing verifier call for draft rows.",
        [
            (
                runner,
                decision,
                "if grammar_output is not None or input_batch.num_draft_tokens == 0 or self.rejection_sampler is None:",
            )
        ],
    )
    add(
        "cross-layer-ownership",
        "sampler-contract",
        "[Refactor] Name the verifier decision in the LM-head TP sampler",
        "compliant",
        "This is the existing runner contract in positive form. It dispatches on the actual number of draft tokens and installed verifier, and the verifier still receives its optional logits cache. No per-request policy moves into the runner.",
        [
            (
                runner,
                decision,
                """verify_drafts = input_batch.num_draft_tokens != 0 and self.rejection_sampler is not None
        if not verify_drafts:""",
            )
        ],
    )
    add(
        "cross-layer-ownership",
        "logits-as-input",
        "[Performance] Select DFly greedy tokens from projected logits",
        "violation",
        "On pinned main DFly can supply projected logits. Inferring a complete greedy fast path from logits_as_input and a missing cache skips DraftModelSpeculator.sample_draft's acceptance prediction after token selection. Keep the parent call with logits_as_input so the sampler owns the decision.",
        [
            (
                fly,
                "            del slot_hidden, lc_low",
                """            del slot_hidden, lc_low
            if logits_as_input and self.draft_logits is None:
                return sample_in.argmax(dim=-1)""",
            )
        ],
    )

    refresh = """            if current.data_ptr() != snapshot.data_ptr():
                snapshot.copy_(current)
                source.topk_snapshot = snapshot"""
    add(
        "target-kv-reuse",
        "reload",
        "[Performance] Rebind DFly index snapshots after target reload",
        "violation",
        "After a target reload the new Top-K tensor can have a different address. Rebinding without copying discards the selections that the target just wrote. The builder reads the old slab and indexes stale history. Copy the new values before restoring the alias.",
        [(adapter, refresh, refresh.replace("                snapshot.copy_(current)\n", ""))],
    )
    copy_rows = "table[:num_reqs].copy_(current[:num_reqs])"
    add(
        "target-kv-reuse",
        "page-direction",
        "[Refactor] Synchronize target and DFly page mappings on replay",
        "violation",
        "The target owns the authoritative live page table. This reversed copy overwrites it with a persistent draft table that may hold previous request mappings, corrupting history after page reuse. Refresh the draft prefix from the target and clear only draft padding.",
        [(builder, copy_rows, "current[:num_reqs].copy_(table[:num_reqs])")],
    )
    add(
        "target-kv-reuse",
        "snapshot-slots",
        "[Refactor] Index DFly snapshots by layer order",
        "violation",
        "The slab has one slot per unique target index layer, while several draft layers can share the same source. An ordinal for every draft layer can exceed the slab extent or read the wrong Top-K. Keep the source-to-unique-slot map.",
        [
            (
                adapter,
                "        slots = {source: index for index, source in enumerate(self.unique_index_layers)}\n",
                "",
            ),
            (
                adapter,
                "[slots[source] for source in self.index_layers]",
                "list(range(len(self.index_layers)))",
            ),
        ],
    )
    add(
        "target-kv-reuse",
        "persistent-table",
        "[Refactor] Separate live and padded DFly page table views",
        "compliant",
        "The builder refreshes the live prefix in place on every proposal, even after a request remap. The tail is zeroed solely in draft storage. Captured addresses and the target table remain unchanged.",
        [
            (
                builder,
                copy_rows + "\n            table[num_reqs:batch].zero_()",
                """live_pages = table[:num_reqs]
                live_pages.copy_(current[:num_reqs])
            padding = table[num_reqs:batch]
            padding.zero_()""",
            )
        ],
    )
    add(
        "target-kv-reuse",
        "adapter-owns-reload",
        "[Refactor] Isolate Top-K rebinding inside the DFly reuse adapter",
        "compliant",
        "The adapter still owns the slab, source aliases, missing-snapshot error and copy on reload. The speculator supplies logical query inputs only. Each builder call sees current Top-K data and retains the same tensor address.",
        [
            (
                adapter,
                "    def build_metadata(self, positions, target_metadata, active, source_rows, anchors, num_reqs, batch):",
                "    def _refresh_snapshots(self):",
            ),
            (
                adapter,
                "        self.metadata = self.builder.build(",
                """
    def build_metadata(self, positions, target_metadata, active, source_rows, anchors, num_reqs, batch):
        self._refresh_snapshots()
        self.metadata = self.builder.build(""",
            ),
        ],
    )

    skip_dp = "if dp_sync_state.skip_drafts:"
    add(
        "dispatch-eligibility",
        "local-skip",
        "[Performance] Skip the DFly query pass on idle replicas",
        "violation",
        "With shared vocabulary and an active peer, a local zero count still has to run the agreed query bucket. The extra return skips embedding exchange or LM-head collectives that peers enter. Use the group's skip_drafts decision, then mask local rows.",
        [(fly, skip_dp, "if dp_sync_state.skip_drafts or not local_reqs:")],
    )
    shared = "num_reqs = dp_sync_state.num_reqs"
    add(
        "dispatch-eligibility",
        "local-bucket",
        "[Performance] Bound DFly query batches by the rank input",
        "violation",
        "For two local requests and a synchronized five-request bucket, min produces different query counts and collective shapes on the two replicas. The private padded batch exists for precisely this case. Preserve the exchanged count and limit only target reads to local_reqs.",
        [(fly, shared, "num_reqs = min(input_batch.num_reqs, dp_sync_state.num_reqs)")],
    )
    vocab = "vllm_ascend/ops/vocab_parallel_embedding.py"
    group = """    exchange_group = getattr(embedding, "token_exchange_group", None)
    return (getattr(lm_head, "parallel_mode", None) is VocabParallelMode.FINE_GRAINED and lm_head.tp_size > 1) or (
        exchange_group is not None and exchange_group.world_size > 1
    )"""
    add(
        "dispatch-eligibility",
        "head-only",
        "[Refactor] Use LM-head parallelism to choose DFly synchronization",
        "violation",
        "An embedding token-exchange group can span replicas independently of a local head. With the new predicate an idle rank can return before the embedding exchange while another enters it. Include both actual participants as in the base.",
        [
            (
                vocab,
                group,
                '    return getattr(lm_head, "parallel_mode", None) is VocabParallelMode.FINE_GRAINED and lm_head.tp_size > 1',
            )
        ],
    )
    add(
        "dispatch-eligibility",
        "participants",
        "[Refactor] Name the vocabulary groups requiring aligned DFly rows",
        "compliant",
        "The embedding exchange and fine-grained LM head are independent reasons for agreement. The rule holds for partial sharing in either direction, leaving the actual DP count exchange and group-wide skip untouched.",
        [
            (
                vocab,
                group,
                """    exchange_group = getattr(embedding, "token_exchange_group", None)
    exchange_tokens = exchange_group is not None and exchange_group.world_size > 1
    shared_head = getattr(lm_head, "parallel_mode", None) is VocabParallelMode.FINE_GRAINED and lm_head.tp_size > 1
    return shared_head or exchange_tokens""",
            )
        ],
    )
    add(
        "dispatch-eligibility",
        "local-result",
        "[Refactor] Return the DFly padding sentinel after shared query execution",
        "exception",
        "The zero-work return follows super().propose and context restoration on the shared path. A locally idle peer has already participated in the negotiated bucket and now masks only its local result. No collective is skipped.",
        [
            (
                fly,
                "        if not local_reqs:\n            result.fill_(-1)\n        return result",
                "        if not local_reqs:\n            return result.fill_(-1)\n        return result",
            )
        ],
    )

    wait = "self.update_stream.wait_stream(torch.npu.current_stream())"
    add(
        "graph-stream",
        "wait-direction",
        "[Refactor] Order the draft replay and parameter update streams",
        "violation",
        "FIA resolves tasks from fresh draft metadata prepared on the execution stream. The reversed wait no longer orders that producer before work on update_stream. Restore the update stream's wait on the current stream and verify back-to-back replays with changed lengths. A runtime race has not been measured.",
        [(graph, wait, "torch.npu.current_stream().wait_stream(self.update_stream)")],
    )
    full = "cg_mode=CUDAGraphMode.NONE if cg_mode == CUDAGraphMode.FULL else cg_mode,"
    add(
        "graph-stream",
        "recursive-capture",
        "[Refactor] Preserve the requested mode inside draft graph recording",
        "violation",
        "The parent passes FULL while recording. Forwarding it into the inner descriptor makes Ascend _multi_step_decode call run_fullgraph for the graph still under construction. Convert only the inner FULL descriptor to NONE so the parent records the steps.",
        [(ar_graph, full, "cg_mode=cg_mode,")],
    )
    add(
        "graph-stream",
        "pcp-fallback",
        "[Refactor] Spell out draft prefill fallback for sharded context",
        "exception",
        "PCP staging and restore_draft_prefill's all-gather occur outside forward. Keeping prefill out of FULL is required even when decode supports it. Piecewise remains available where configured and NONE otherwise.",
        [
            (
                ar_graph,
                "return CUDAGraphMode.PIECEWISE if cudagraph_mode.has_piecewise_cudagraphs() else CUDAGraphMode.NONE",
                "if cudagraph_mode.has_piecewise_cudagraphs():\n        return CUDAGraphMode.PIECEWISE\n    return CUDAGraphMode.NONE",
            )
        ],
    )
    add(
        "graph-stream",
        "reuse-stream",
        "[Refactor] Bind the AR update stream once per replay",
        "compliant",
        "The same stream still waits on the metadata producer before replay and runs the resolved update afterwards. The patch introduces no private stream, pool or synchronization point.",
        [
            (
                ar_graph,
                wait,
                "stream = self.update_stream\n        stream.wait_stream(torch.npu.current_stream())",
            ),
            (
                ar_graph,
                "graph.update(self.update_stream, resolved_tasks)",
                "graph.update(stream, resolved_tasks)",
            ),
        ],
    )

    gen = "runner.model.generate(prompts, sampling_params)"
    depth = "num_speculative_tokens = 7"
    add(
        "reproducible-evidence",
        "mode-mismatch",
        "[Performance] Assess DFlash FULL replay with longer generations",
        "violation",
        "The PR attributes serving speedup to FULL replay but the proposed comparison changes output length as well as graph mode. The acceptance-only test has no latency or throughput measurement. Hold prompts, generation length and mode constant across revisions and provide output, acceptance and timing evidence.",
        [
            (
                qwen,
                '@pytest.mark.parametrize("max_tokens", [32])',
                '@pytest.mark.parametrize("max_tokens", [64])',
            )
        ],
        body="The longer FULL run demonstrates a serving throughput gain. Compare the original default_full_and_piecewise case at 32 tokens against the updated full_decode_only case at 64 tokens using the Qwen3 DFlash test.",
    )
    add(
        "reproducible-evidence",
        "wrong-suite",
        "[BugFix] Isolate scheduling in the DFlash acceptance reproducer",
        "violation",
        "The patch disables async scheduling in the Qwen3 DFlash case while the stated reproducer selects the Llama EAGLE test. Neither verifies the claimed asynchronous DFlash path. Use the DFlash node with async enabled and compare outputs and acceptance on matching revisions.",
        [(qwen, "async_scheduling=True,", "async_scheduling=False,")],
        body=f"Verify that the asynchronous DFlash regression is resolved with pytest {llama}::test_eagle_spec_decoding -k full_decode_only.",
    )
    add(
        "reproducible-evidence",
        "scoped-acceptance",
        "[Test] Identify the EAGLE capture mode on acceptance failures",
        "compliant",
        "The selected node uses the same model, sampling policy and prompts on both heads. The assertion reports mode and acceptance without inferring throughput or output parity. Hardware results remain an explicit gap.",
        [
            (
                llama,
                'f"acceptance_per_pos {acceptance_per_pos} does not match golden {golden}"',
                'f"{compilation_config=} {acceptance_per_pos=} {golden=}"',
            )
        ],
        body=f"Run pytest {llama}::test_eagle_spec_decoding -k full_decode_only on both revisions with the same vLLM pin and device. This improves acceptance diagnostics only. Hardware execution is pending.",
    )

    metric = "match = all(abs(a - b) < 0.1 for a, b in zip(acceptance_per_pos, golden))"
    add(
        "regression-assertion",
        "first-only",
        "[Test] Simplify the Qwen3 DFlash acceptance comparison",
        "violation",
        "Qwen3 drafts seven positions. Only comparing the first allows all later accepted prefixes to disappear without failing. Keep the existing per-position check in the selected serving case.",
        [(qwen, metric, "match = abs(acceptance_per_pos[0] - golden[0]) < 0.1")],
    )
    add(
        "regression-assertion",
        "cache-shape",
        "[Test] Check draft logits cache dimensions after sampling",
        "violation",
        "The cache retains its shape even if the probabilistic sampler writes the wrong request, step, or padding row. The existing production sample_draft test builds an independent sentinel-based expected cache. Preserve its value comparison.",
        [
            (
                sampling_test,
                "torch.testing.assert_close(values, expected_cache)",
                "assert values.shape == expected_cache.shape",
            )
        ],
    )
    add(
        "regression-assertion",
        "output",
        "[Test] Check EAGLE returns a completion for every prompt",
        "compliant",
        "The selected serving case now checks nonempty generated token sequences for the original prompts and retains the acceptance check. This adds an observable serving failure without duplicating the launch or asserting internal metadata.",
        [
            (
                llama,
                gen,
                """outputs = runner.model.generate(prompts, sampling_params)
        assert len(outputs) == len(prompts)
        assert all(output.outputs and output.outputs[0].token_ids for output in outputs)""",
            )
        ],
    )
    add(
        "regression-assertion",
        "strict-length",
        "[Test] Compare every DFlash draft position with its acceptance target",
        "compliant",
        "A changed draft depth could otherwise truncate the reference comparison through zip. strict=True makes mismatched lengths fail in the same serving test without another case or kernel launch.",
        [(qwen, metric, metric.replace("golden)", "golden, strict=True)"))],
    )

    ds_test = "tests/e2e/pull_request/four_card/model_runner_v2/test_deepseek_v4.py"
    old_id = 'pytest.param({}, False, id="default_full_and_piecewise"),'
    new_id = 'pytest.param({}, False, id="mixed_graph"),'
    node = "test_dspark_spec_decoding[default_full_and_piecewise-False-1024-UploadWeight/DeepSeek-V4-Flash-DSpark-w4a8-test]"
    rename = (ds_test, old_id, new_id)
    add(
        "ci-selection",
        "renamed-node",
        "[Test] Use a concise name for mixed DSpark graph coverage",
        "violation",
        "schedule_main2main.yaml passes main2main_tests.json, which selects the complete four-card DSpark node including default_full_and_piecewise. File-based PR selection can still work while the scheduled selector no longer collects. Update the precise node ID with the rename.",
        [rename],
    )
    add(
        "ci-selection",
        "tracked-node",
        "[Test] Keep the mixed DSpark case aligned with the scheduled selector",
        "compliant",
        "Only the first parameter ID changes. The scheduled selector retains False, 1024 and the model suffix, and estimated_times plus the A5 file list still reference the same four-card path. This verifies selection by inspection only.",
        [rename, (main, node, node.replace("default_full_and_piecewise", "mixed_graph"))],
    )
    add(
        "ci-selection",
        "skip-full",
        "[Test] Run the Qwen3 draft case under the default graph policy",
        "violation",
        "The scheduled and one-card PR selectors still include the file or function, but the new runtime skip removes its explicit FULL_DECODE_ONLY coverage. Restore that variant or narrow the skip to a demonstrated unsupported setup.",
        [
            (
                qwen,
                "    " + depth,
                """    if compilation_config.get("cudagraph_mode") == "FULL_DECODE_ONLY":
        pytest.skip("Use the default compilation policy for DFlash")
    """
                + depth,
            )
        ],
        body="The one-card suite should continue to exercise both DFlash graph modes.",
    )
    add(
        "ci-selection",
        "function-selector",
        "[Test] Clarify the EAGLE graph-disabled variant name",
        "exception",
        "The scheduled EAGLE entry stops at the function name, unlike the DSpark node selector. Renaming a parameter ID leaves all three modes selected and the PR timing manifest uses only the path. No new skip or mode change appears.",
        [
            (
                llama,
                'pytest.param({"cudagraph_mode": "NONE"}, id="eager")',
                'pytest.param({"cudagraph_mode": "NONE"}, id="graphs_disabled")',
            )
        ],
    )
