"""Weight residency, attention, router capture and sampling during rollout."""


def build(s):
    worker = "vllm_ascend/worker/worker.py"
    graph = "vllm_ascend/device_allocator/sleep_mem_optimized.py"
    camem = "vllm_ascend/device_allocator/camem.py"
    scale = "vllm_ascend/attention/mxfp_v_scale.py"
    gdn = "vllm_ascend/attention/gdn.py"
    fa = "vllm_ascend/attention/fa3_v1.py"
    selector = "vllm_ascend/attention/backend_selector.py"
    routing = "vllm_ascend/ops/fused_moe/routed_experts_capture.py"
    mask = "vllm_ascend/ops/triton/sample/sampling_mask.py"
    replay = "vllm_ascend/worker/v2/sample/trace_replay.py"
    mm = "vllm_ascend/ops/triton/batch_invariant/matmul.py"
    softmax = "vllm_ascend/ops/triton/batch_invariant/softmax.py"

    def case(key, title, kind, why, path, old, new, *extra, body=""):
        s.add(
            "L2-rl#" + rule, key, "[Refactor][RL] " + title, kind, why, [(path, old, new), *extra], body=body
        )

    rule = "derived-refresh"
    case(
        "bias",
        "Refresh the recurrent gate bias directly from the loaded weights",
        "violation",
        "Replacing _recurrent_dt_bias_fp32 on every reload leaves the captured recurrentGDN reader at "
        "the original address. Use bias.copy_ when shape and device match so replay sees B's bytes.",
        gdn,
        "        bias.copy_(layer.dt_bias)",
        "        layer._recurrent_dt_bias_fp32 = layer.dt_bias.float().clone()",
    )
    case(
        "backup",
        "Streamline the QSA V-scale refresh while KV is suspended",
        "violation",
        "A suspended-KV update can change QSA calibration. Removing the CPU snapshot update leaves A's "
        "bytes in restore_cache after loading B. Copy the refreshed scale into its backup before wake.",
        scale,
        "        self.layer._refresh_mxfp_v_scale()\n        self.value_scale_cpu.copy_(self.value_scale)",
        "        self.layer._refresh_mxfp_v_scale()",
    )
    case(
        "in-place",
        "Publish a detached checkpoint bias to the recurrent gate",
        "compliant",
        "detach removes gradient bookkeeping from the source only. The existing FP32 buffer receives "
        "the new bytes in place, so the captured recurrentGDN argument keeps its data pointer.",
        gdn,
        "bias.copy_(layer.dt_bias)",
        "bias.copy_(layer.dt_bias.detach())",
    )
    case(
        "snapshot",
        "Make the KV restore source explicit in the MXFP page filler",
        "compliant",
        "A KV-only wake can precede weight remapping. restore_cache still copies the refreshed CPU "
        "snapshot to the page device, writes all scale pages and rebuilds the template used on reuse.",
        scale,
        "fill_mxfp_v_scale_cache(self.value_scale_cpu.to(device=pages.device), pages)",
        "calibration = self.value_scale_cpu.to(device=pages.device)\n        fill_mxfp_v_scale_cache(calibration, pages)",
    )

    rule = "sleep-ownership"
    case(
        "pool",
        "Route worker discards through the common allocation cleanup path",
        "violation",
        "A KV-only discard with live weights now forwards a weights tag too. Those bytes can be lost "
        "even though the matching wake restores only KV. Forward exactly the requested pool tags.",
        worker,
        "super().discard(tags)",
        'super().discard(("weights", "kv_cache") if "kv_cache" in tags else tags)',
    )
    case(
        "offload",
        "Use a common CaMem sleep policy across rollout levels",
        "violation",
        "Passing an empty offload set discards level-1 weights that should have a CPU backup. "
        "A weights wake can remap storage but cannot restore those bytes. Forward the caller's offload_tags.",
        camem,
        "super().sleep(offload_tags, discardable)",
        "super().sleep((), discardable)",
    )
    case(
        "alias",
        "Register static MXFP cache components on their owning layer",
        "violation",
        "KV-sharing aliases bind the same scale pages. Restricting the static component marker to the "
        "owner lets block zeroing through an alias overwrite live calibration. Mark every bound alias.",
        scale,
        "        # Aliases must also exclude the static component from block zeroing.\n"
        "        layer.static_kv_cache_components = (cls.cache_component,)",
        '        if not getattr(layer, "kv_sharing_target_layer_name", None):\n'
        "            layer.static_kv_cache_components = (cls.cache_component,)",
    )
    case(
        "tags",
        "Name the weight-bearing pool check before a discard",
        "compliant",
        "Discard still validates NZ before changing weight allocations and synchronizes KV releases. "
        "The exact tag tuple reaches the parent, so a KV-only discard preserves the live weights.",
        worker,
        '        if "weights" in tags:\n            # Fail before unregistering',
        '        releases_weights = "weights" in tags\n        if releases_weights:\n            # Fail before unregistering',
    )
    case(
        "shared",
        "Separate shared page metadata from MXFP backup ownership",
        "exception",
        "Only the owner snapshots shared scales, while every bound layer retains the static-component "
        "marker. One backup is sufficient because aliases share the same storage.",
        scale,
        '        if not getattr(layer, "kv_sharing_target_layer_name", None):\n            state = cls(layer)',
        '        shared_target = getattr(layer, "kv_sharing_target_layer_name", None)\n'
        "        if not shared_target:\n            state = cls(layer)",
    )

    rule = "staged-wake"
    pending = "            if wake_kv:\n                self._extra_cleanup_pending = False"
    case(
        "pending",
        "Complete extra cleanup after the first successful wake",
        "violation",
        "A weights-only wake restores HCCL while ACL graph recapture waits for KV. Clearing pending "
        "then skips the second manager call, leaving the graphs released. Clear it only after KV wake.",
        worker,
        "            # A weights-only wake restores HCCL but leaves graph recapture to\n"
        "            # the KV-cache wake, so the restore is complete only then.\n" + pending,
        "            self._extra_cleanup_pending = False",
    )
    case(
        "recapture",
        "Dispatch graph wake from the restored worker pools",
        "violation",
        "Dropping tags converts a weights-only wake into a full graph wake. capture_model runs with "
        "KV still unmapped before the trainer has loaded new weights. Forward the partial tags.",
        graph,
        "self.acl_graph.wakeup(tags)",
        "self.acl_graph.wakeup()",
    )
    case(
        "communicator",
        "Restore the ACL graph manager before distributed state",
        "violation",
        "Graph capture can invoke tensor-parallel collectives after sleep destroyed process groups. "
        "Restoring HCCL after capture is too late. Wake the communicator before calling the graph manager.",
        graph,
        "        self.hccl.wakeup()\n        model_runner = self._model_runner_getter()",
        "        model_runner = self._model_runner_getter()",
        (
            graph,
            "            self.acl_graph.wakeup(tags)",
            "            self.acl_graph.wakeup(tags)\n        self.hccl.wakeup()",
        ),
    )
    case(
        "defer",
        "Give graph recapture an explicit KV readiness condition",
        "compliant",
        "A full wake or KV-bearing wake can recapture after the parent maps the pools. The supported "
        "weights-first sequence still returns early from the graph manager and leaves the anchor alive.",
        graph,
        '        if tags is not None and "kv_cache" not in tags:',
        '        kv_ready = tags is None or "kv_cache" in tags\n        if not kv_ready:',
    )
    case(
        "distributed",
        "Keep HCCL teardown independent of graph availability",
        "compliant",
        "Workers with no captured graphs still execute the same HCCL teardown as graph-bearing peers. "
        "The graph-specific cleanup remains conditional on use_aclgraph.",
        graph,
        "        if model_runner.use_aclgraph:\n            self.acl_graph.sleep()\n        self.hccl.sleep()",
        "        release_graphs = model_runner.use_aclgraph\n        if release_graphs:\n"
        "            self.acl_graph.sleep()\n        # All ranks must participate, including eager ranks.\n        self.hccl.sleep()",
    )

    rule = "batch-invariance"
    case(
        "sum",
        "Share a softmax denominator when processing multiple rows",
        "violation",
        "The registered batch-invariant softmax now sums exponentials over every request. Two identical "
        "rows each get half the standalone probability. Reduce along the caller's dimension with keepdim.",
        softmax,
        "sum_exp_x = torch.sum(exp_x, dim=dim, keepdim=True)",
        "sum_exp_x = torch.sum(exp_x) if input_.ndim > 1 else torch.sum(exp_x, dim=dim, keepdim=True)",
    )
    case(
        "reduction",
        "Adjust the persistent matrix kernel for short decode batches",
        "violation",
        "The Triton mm path now groups K into different dot products at M=128. For K=128 with nonzero "
        "products 2**24, 1 and -2**24 at 0, 64 and 96, rounding can differ by grouping. "
        "Keep K tiling independent of co-batched or padded rows.",
        mm,
        "    BLOCK_M, BLOCK_N, BLOCK_K = 128, 128, 64",
        "    BLOCK_M, BLOCK_N = 128, 128\n    BLOCK_K = 32 if M < 128 else 64",
    )
    case(
        "batch",
        "Iterate over individual matrix pairs in invariant bmm",
        "compliant",
        "The registered bmm implementation still pairs a[i] only with b[i], retaining their original "
        "batch order and the same persistent reduction. Neither padding nor permutation alters a pair.",
        mm,
        "        results = []\n        for i in range(a.shape[0]):\n            results.append(matmul_persistent(a[i], b[i]))",
        "        results = [matmul_persistent(left, right) for left, right in zip(a, b, strict=True)]",
    )
    case(
        "softmax",
        "Reuse a named row maximum in the invariant softmax",
        "compliant",
        "Both max and sum operate on the requested dimension with singleton axes retained. Reordering "
        "the other rows cannot change one request's shift or denominator.",
        softmax,
        "    input_max = torch.amax(input_, dim=dim, keepdim=True)\n    input_ = input_ - input_max\n"
        "    exp_x = torch.exp(input_)",
        "    row_max = torch.amax(input_, dim=dim, keepdim=True)\n    exp_x = torch.exp(input_ - row_max)",
    )

    rule = "training-consistency"
    guard = "if not (rl_config.enabled and rl_config.enable_training_consistency):"
    prefill = "prefill_query_start_loc = prefill_query_start_loc[num_decodes:] - num_decode_tokens"
    case(
        "dispatch",
        "Group the training attention backend with deterministic execution",
        "violation",
        "An enabled training-consistency rollout with batch invariance off is supported. The additional "
        "condition sends it to another backend despite requesting FA3. Keep the options independent.",
        selector,
        guard,
        "if not (rl_config.enabled and rl_config.enable_training_consistency and rl_config.enable_batch_invariant):",
    )
    case(
        "mixed",
        "Index FA3 prefill rows after decoding requests",
        "violation",
        "For one two-token decode followed by a prefill, the sliced query begins after two tokens. "
        "Subtracting one request leaves cu_seqlens_q starting at one. Rebase by num_decode_tokens.",
        fa,
        prefill,
        "prefill_query_start_loc = prefill_query_start_loc[num_decodes:] - num_decodes",
    )
    case(
        "causality",
        "Set the mixed-batch FA3 causal flag per attention phase",
        "violation",
        "When decode and prefill coexist the prefill call now disables causality. The first prefill "
        "token can read later tokens of its own prompt. Keep causal=True on every prefill call.",
        fa,
        "True,  # enable causal for prefill",
        "num_decodes == 0,",
    )
    case(
        "offset",
        "Make the FA3 prefill offset relative to the sliced query",
        "compliant",
        "The slice starts at the first prefill request, then subtracts the number of preceding decode "
        "tokens. A multi-token decode therefore still yields a zero-based cumulative prefill vector.",
        fa,
        prefill,
        "prefill_offsets = prefill_query_start_loc[num_decodes:]\n"
        "                prefill_query_start_loc = prefill_offsets - num_decode_tokens",
    )
    case(
        "independent",
        "Name the training consistency request in the FA3 selector",
        "compliant",
        "The selector still requires enabled RL and training consistency, independently of batch "
        "invariance. PCP, MLA, SFA and missing backend checks continue to run in their original order.",
        selector,
        guard,
        "training_consistency = rl_config.enabled and rl_config.enable_training_consistency\n"
        "    if not training_consistency:",
    )

    rule = "routing-replay"
    sp = "start = sum(sizes[: dp_rank * shards_per_dp])"
    mc2 = (
        "topk_ids = topk_ids.view(tp_size, -1, topk_ids.shape[1])[:, : prepare.num_tokens].reshape(\n"
        "                -1, topk_ids.shape[1]\n            )"
    )
    case(
        "offsets",
        "Use logical DP counts to index gathered expert IDs",
        "violation",
        "For [5, 9] real rows and physical SP shards [3, 3, 5, 5], DP1 starts at six, not five. "
        "The changed slice captures padding in place of DP1's first routing row. Sum the prior SP sizes.",
        routing,
        "shards_per_dp = len(sizes) // len(counts)\n        " + sp,
        "start = int(counts[:dp_rank].sum().item())",
    )
    case(
        "padding",
        "Trim the collected MC2 expert rows in a single slice",
        "violation",
        "With two shards [A,B,pad] and [C,D,pad], taking four leading rows returns A,B,pad,C. "
        "Remove the MC2 suffix independently on each TP shard before flattening.",
        routing,
        mc2,
        "topk_ids = topk_ids[: tp_size * prepare.num_tokens]",
    )
    case(
        "uneven",
        "Name the boundary between DP routing shards",
        "compliant",
        "The sum still covers all physical SP shards on earlier DP ranks. For [3,3,5,5] rank one "
        "begins at six and the final slice returns its nine logical rows.",
        routing,
        sp,
        "first_shard = dp_rank * shards_per_dp\n        start = sum(sizes[:first_shard])",
    )
    case(
        "gather",
        "Express per-shard MC2 unpadding with flatten",
        "compliant",
        "The gathered rows are first separated by TP rank. Slicing within each rank removes its "
        "padding before flatten(0,1), preserving the token order and top-k dimension.",
        routing,
        mc2,
        "shards = topk_ids.view(tp_size, -1, topk_ids.shape[1])\n"
        "            topk_ids = shards[:, : prepare.num_tokens].flatten(0, 1)",
    )

    rule = "sampling-mask"
    source = "source_row = tl.load(cu_num_logits_ptr + req_idx) + slot_idx"
    case(
        "stride",
        "Derive source logits from the request-major output grid",
        "violation",
        "SamplingMaskTensors.from_logits mounts this override. With two output slots per request but "
        "only one logits row for the first request, the second starts at one, not two. Use cu_num_logits "
        "to avoid shifting the support to another step or reading past the logits.",
        mask,
        source,
        "source_row = req_idx * ROWS_PER_REQUEST + slot_idx",
    )
    case(
        "bits",
        "Use high-bit-first packing for token support masks",
        "violation",
        "The registered wrapper leaves compact IDs empty, so upstream decodes the packed bytes. Token "
        "0 now sets bit 7 and decodes as 7. Preserve the little-endian bit position for each token.",
        mask,
        "bit_weights = (1 << tl.arange(0, 8))[:, None]",
        "bit_weights = (1 << (7 - tl.arange(0, 8)))[:, None]",
    )
    case(
        "tail",
        "Round vocabulary width for the mask output allocation",
        "compliant",
        "Ceiling division still reserves a final byte for vocabulary size nine. The kernel masks the "
        "seven unused bits and keeps token eight representable for the exact packed fallback.",
        mask,
        "packed_width = triton.cdiv(vocab_size, _BITS_PER_BYTE)",
        "packed_width = (vocab_size + _BITS_PER_BYTE - 1) // _BITS_PER_BYTE",
    )
    case(
        "inactive",
        "Separate committed-token count from the sampling mask predicate",
        "compliant",
        "A slot beyond num_sampled_tokens stays inactive, so it never dereferences the adjacent "
        "request's logits. Its zero count and zero bits survive the upstream exact-mask path.",
        mask,
        "is_active = slot_idx < tl.load(num_sampled_tokens_ptr + req_idx)",
        "committed = tl.load(num_sampled_tokens_ptr + req_idx)\n    is_active = slot_idx < committed",
    )

    rule = "trace-replay"
    case(
        "mapping",
        "Normalize request indices before replaying sampled tokens",
        "violation",
        "The apply_trace_tokens override now sorts [1,0] without moving the sampled rows. A traced "
        "request can force a token on its untraced neighbor instead. Pass the active row mapping intact.",
        replay,
        "        idx_mapping,\n        trace_token_ids,",
        "        idx_mapping.sort().values,\n        trace_token_ids,",
    )
    case(
        "position",
        "Advance the trace cursor at sampler dispatch",
        "violation",
        "The upstream kernel computes the decode position from total_len minus prompt_len. Adding one "
        "skips the first forced token and prematurely exhausts a one-token trace. Forward the original lengths.",
        replay,
        "        total_len,\n        prompt_len,",
        "        total_len + 1,\n        prompt_len,",
    )
    case(
        "launch",
        "Name the active trace-replay grid",
        "compliant",
        "The mounted wrapper still launches one program per active mapping entry. A zero-request batch "
        "returns before launch, and original row order and lengths reach the same upstream kernel.",
        replay,
        "    trace_replay._trace_replay_kernel[(num_reqs,)](",
        "    active_grid = (num_reqs,)\n    trace_replay._trace_replay_kernel[active_grid](",
    )
    case(
        "stride",
        "Name the physical row stride of a replay trace",
        "compliant",
        "The physical leading stride is preserved independently of logical trace lengths. Reordered "
        "requests retain their own row and the kernel can still skip empty and exhausted traces.",
        replay,
        "    trace_replay._trace_replay_kernel[(num_reqs,)](",
        "    trace_row_stride = trace_token_ids.stride(0)\n    trace_replay._trace_replay_kernel[(num_reqs,)](",
        (replay, "        trace_token_ids.stride(0),", "        trace_row_stride,"),
    )
