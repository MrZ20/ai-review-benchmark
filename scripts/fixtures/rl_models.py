"""Rollout model loaders and quantized checkpoint conversion."""


def build(s):
    target = "vllm_ascend/models/deepseek_v4/model.py"
    mtp = "vllm_ascend/models/deepseek_v4/mtp.py"
    table = "vllm_ascend/models/deepseek_v41/engram/embedding.py"
    fp8 = "vllm_ascend/quantization/methods/w8a8/fp8_block.py"
    w8 = "vllm_ascend/quantization/methods/w8a8/w8a8_static.py"
    gdn = "vllm_ascend/attention/gdn.py"
    hccl = "vllm_ascend/distributed/weight_transfer/hccl_engine.py"
    ipc = "vllm_ascend/distributed/weight_transfer/npu_ipc_engine.py"
    linear = "vllm_ascend/ops/linear.py"

    def case(key, title, kind, why, path, old, new, *extra, body=""):
        s.add(
            "L2-rl#" + rule, key, "[Refactor][RL] " + title, kind, why, [(path, old, new), *extra], body=body
        )

    rule = "weight-processing"
    delegate = "        super().process_weights_after_loading(layer)\n        skip_weight_nz_conversion"
    case(
        "preflight",
        "Let linear layers choose whether to run layout processing",
        "violation",
        "A layer with skip_weight_nz_conversion=True still needs its parent post-load hook. "
        "The new branch bypasses that hook on both startup and reload even though the flag governs "
        "only the optional NZ conversion. Delegate once unconditionally.",
        linear,
        delegate,
        '        if not getattr(layer, "skip_weight_nz_conversion", False):\n'
        "            super().process_weights_after_loading(layer)\n        skip_weight_nz_conversion",
    )
    case(
        "expert",
        "Isolate the source of each resolved expert during conversion",
        "violation",
        "For E stacked experts, weight.clone()[expert] allocates E matrices for every single expert. "
        "The resolver reads a slice into independent output storage. Pass weight[expert] directly "
        "or clone only that slice if ownership is required.",
        fp8,
        "weight[expert], scale_inv[expert], self.block_n, self.block_k, self.model_dtype",
        "weight.clone()[expert], scale_inv[expert], self.block_n, self.block_k, self.model_dtype",
    )
    case(
        "scales",
        "Reuse the expanded W8A8 activation scale when preparing its reciprocal",
        "compliant",
        "The first repeat already supplies the full activation scale. Reading its data for the reciprocal "
        "eliminates a second repeat. The parameter still uses replace_parameter and the independent "
        "reciprocal still uses refill_derived for stable reload storage.",
        w8,
        'refill_derived(layer, "aclnn_input_scale_reciprocal", 1 / layer.input_scale.data.repeat(expanding_factor))',
        'refill_derived(layer, "aclnn_input_scale_reciprocal", 1 / layer.aclnn_input_scale.data)',
    )
    case(
        "buffer",
        "Make recurrent bias storage initialization explicit",
        "exception",
        "The FP32 bias is a registered nonpersistent buffer consumed by recurrentGDN. Explicit in-place "
        "copy is appropriate here. refill_derived is for independent plain attributes, and the existing "
        "shape/device check still permits replacement only when the old buffer cannot be reused.",
        gdn,
        "            bias = torch.empty_like(layer.dt_bias, dtype=torch.float32)\n"
        "            layer._recurrent_dt_bias_fp32 = bias\n        bias.copy_(layer.dt_bias)",
        "            layer._recurrent_dt_bias_fp32 = torch.empty_like(layer.dt_bias, dtype=torch.float32)\n"
        "        layer._recurrent_dt_bias_fp32.copy_(layer.dt_bias)",
    )

    rule = "model-adaptation"
    handoff = "        self.model.load_weights(weights)"
    case(
        "prefix",
        "Normalize IPC names for Qwen draft checkpoints",
        "violation",
        "The Qwen EAGLE3 checkpoint adapter strips model. because its loader adds the prefix. "
        "The transport now restores it for that architecture, so live names can resolve to model.model.* "
        "while cold loading succeeds. Leave checkpoint namespaces to the model adapter.",
        ipc,
        handoff,
        '        if type(self.model).__name__ == "Eagle3Qwen3ForCausalLM":\n'
        '            weights = [(f"model.{name}", weight) for name, weight in weights]\n' + handoff,
        body="Use the same naming convention for the Qwen speculative checkpoint and IPC payload.",
    )
    case(
        "fc",
        "Normalize the DFlash context projection on HCCL receive",
        "violation",
        "qwen3_draft_parameters already emits fc.weight as [hidden, 3*hidden]. The unpacked "
        "DFlash HCCL receiver transposes it by model name, diverging from the adapter, IPC and cold "
        "checkpoint. Forward the adapter's matrix unchanged.",
        hccl,
        "                    self.model.load_weights([(name, weight)])",
        '                    if type(self.model).__name__ == "DFlashQwen3ForCausalLM" and name == "fc.weight":\n'
        "                        weight = weight.t()\n                    self.model.load_weights([(name, weight)])",
    )
    case(
        "device",
        "Resolve IPC device affinity before rebuilding a tensor",
        "compliant",
        "Device remapping belongs to the transport. Both packed and unpacked paths still resolve "
        "the worker's physical UUID and use its local device index, leaving the model-specific "
        "checkpoint name and shape decisions untouched.",
        ipc,
        "        device_index = self.device.index\n        physical_npu_id = npu_generate_uuid(device_index)",
        "        worker_device = self.device\n        device_index = worker_device.index\n"
        "        physical_npu_id = npu_generate_uuid(worker_device.index)",
    )
    case(
        "ownership",
        "Stage HCCL weights in wire order with the negotiated dtype",
        "exception",
        "The receiver can allocate an NPU staging tensor using the agreed wire dtype. It does not "
        "reinterpret any draft checkpoint alias, layout, or offload decision based on model identity.",
        hccl,
        "                    weight = torch.empty(shape, dtype=getattr(torch, dtype), device=self.device)",
        "                    wire_dtype = getattr(torch, dtype)\n"
        "                    weight = torch.empty(shape, device=self.device, dtype=wire_dtype)",
    )

    rule = "targeted-change"
    up = '("gate_up_proj", "up_proj", 1),'
    pair = "                weight_loader(param, loaded_weight, shard_id)\n                break"
    case(
        "merge",
        "Deduplicate stacked projection loading by mapped parameter name",
        "violation",
        "gate_proj and up_proj map to the same gate_up_proj name but distinct shard IDs. A single "
        "IPC chunk with both now drops the second callback, leaving that fused layer incomplete. "
        "Track logical shards rather than suppressing a second name match.",
        target,
        pair,
        "                if name not in loaded_params:\n"
        "                    weight_loader(param, loaded_weight, shard_id)\n                break",
    )
    case(
        "assignment",
        "Share the first projection slot for the fused gate and up loader",
        "violation",
        "Both callbacks now carry shard 0. A layerwise counter can see two loads despite an unwritten "
        "up half and finalize the fused parameter with the gate overwritten. Restore shard 1 for up.",
        target,
        up,
        '("gate_up_proj", "up_proj", 0),',
    )
    case(
        "shards",
        "Name the two stacked projection shard identifiers",
        "compliant",
        "Distinct gate and up contributions reach the same fused parameter exactly once with IDs zero "
        "and one. The expert-specific path remains separate and loading is not deduplicated by name.",
        target,
        "        stacked_params_mapping = [\n"
        '            ("gate_up_proj", "gate_proj", 0),\n            ' + up,
        "        gate_shard, up_shard = 0, 1\n        stacked_params_mapping = [\n"
        '            ("gate_up_proj", "gate_proj", gate_shard),\n'
        '            ("gate_up_proj", "up_proj", up_shard),',
    )
    case(
        "owner",
        "Keep shared Qwen draft parameters out of the update payload",
        "compliant",
        "The adapter excludes the target-owned embedding and output head before stripping model. "
        "EAGLE3 and DFlash therefore keep one owner for shared weights and retain private fc and norm records.",
        "tests/e2e/common/rlhf/weight_transfer/checkpoint_adapters.py",
        "    result = []\n    for name, shape, dtype in parameters:\n"
        '        if name in ("model.embed_tokens.weight", "lm_head.weight"):',
        '    result = []\n    shared_with_target = {"model.embed_tokens.weight", "lm_head.weight"}\n'
        "    for name, shape, dtype in parameters:\n        if name in shared_with_target:",
    )

    rule = "reload-equivalence"
    start = s.read(target).index("                # Route the write through the parameter's loader.")
    end = s.read(target).index("                loaded_params.add(name)", start)
    case(
        "sink",
        "Copy local DeepSeek attention sinks directly to their destination",
        "violation",
        "Cold loading writes a materialized sink, but initialize_layerwise_reload parks it on meta. "
        "A direct copy bypasses online_process_loader, so finalize cannot replay B's TP slice. Use the "
        "parameter's loader for the same slice on both paths.",
        target,
        s.read(target)[start:end],
        "                narrow_weight = loaded_weight.narrow(0, head_start, heads_per_rank)\n"
        "                param.data.copy_(narrow_weight)\n",
    )
    payload = "weight_update_active() or self._is_update_payload(loaded_weight)"
    case(
        "engram",
        "Use the update lifecycle to select Engram payloads",
        "violation",
        "finish_reload may clear the global flag before replaying a buffered device-resident Engram "
        "payload. Consulting only the flag sends B's replay to the disk loader for A. Recognize "
        "the same tensor object during replay as well.",
        table,
        payload,
        "weight_update_active()",
    )
    case(
        "mtp",
        "Slice the local MTP sink heads before delegating weight loading",
        "compliant",
        "The TP interval [head_start, head_start+heads_per_rank) is unchanged. The selected loader "
        "still records the update on meta and replays those exact head bytes during finalization.",
        mtp,
        "narrow_weight = loaded_weight.narrow(0, head_start, heads_per_rank)\n"
        "                weight_loader(param, narrow_weight)",
        "head_end = head_start + heads_per_rank\n                weight_loader(param, loaded_weight[head_start:head_end])",
    )
    case(
        "payload",
        "Identify Engram replay payloads by object identity",
        "compliant",
        "The weak map associates a live tensor object with its id. The new expression still checks "
        "identity, avoiding a tensor equality operation and preserving B's replay after the flag clears.",
        table,
        "        payload = self._update_payloads.get(id(loaded_weight))\n"
        "        return payload is not None and payload is loaded_weight",
        "        return self._update_payloads.get(id(loaded_weight)) is loaded_weight",
    )

    rule = "quantized-update"
    scale_arg = "                weight[expert],\n                scale_inv[expert],"
    case(
        "expert",
        "Reuse the first scale tile when requantizing stacked experts",
        "violation",
        "On a multi-expert reload with distinct scale blocks, expert one now resolves with expert zero's "
        "scale. The newly generated MXFP8 codes and exponents describe the wrong weights. Select "
        "scale_inv[expert] alongside weight[expert].",
        fp8,
        scale_arg,
        "                weight[expert],\n                scale_inv[0],",
    )
    case(
        "pairs",
        "Flatten MXFP8 scale pairs in channel order",
        "violation",
        "npu_dynamic_mx_quant packs consecutive group pairs in [out, in/64, 2]. With four groups, "
        "transposing the last axes emits 0,2,1,3 while weight groups stay 0,1,2,3. Flatten the native "
        "pair axes in order before handing the result to the MXFP8 method.",
        fp8,
        "return quantized, scale.flatten(-2)",
        "return quantized, scale.transpose(-2, -1).flatten(-2)",
    )
    case(
        "bands",
        "Align the MXFP8 scale destination with the current expert band",
        "compliant",
        "The weight and exponent destination use the same row interval and expert index. Reshaping "
        "the native pair bytes to that destination's shape preserves their original order, including "
        "the last short band.",
        fp8,
        "        mx_scale_out[row_start:row_end].copy_(\n"
        "            band_scale.view(torch.uint8).reshape(mx_scale_out[row_start:row_end].shape)\n        )",
        "        scale_rows = mx_scale_out[row_start:row_end]\n"
        "        scale_rows.copy_(band_scale.view(torch.uint8).reshape_as(scale_rows))",
    )
    case(
        "bits",
        "Express the Engram FP8 row update as a byte copy",
        "compliant",
        "The full-table TP slice is selected before the byte views. The copy preserves native FP8 "
        "codes and existing parameter storage without re-quantizing an already quantized payload.",
        table,
        "            param.data.view(torch.uint8).copy_(shard.view(torch.uint8))",
        "            destination = param.data.view(torch.uint8)\n"
        "            source = shard.view(torch.uint8)\n            destination.copy_(source)",
    )
