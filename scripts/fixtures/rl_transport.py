"""Rollout worker, HCCL and IPC review scenarios."""


def build(s):
    root = "vllm_ascend/distributed/weight_transfer/"
    hccl = root + "hccl_engine.py"
    packed = root + "packed_tensor.py"
    sparse = root + "sparse_hccl_engine.py"
    ipc = root + "npu_ipc_engine.py"
    worker = "vllm_ascend/worker/worker.py"
    config = "vllm_ascend/ascend_config.py"

    def case(key, title, kind, why, path, old, new, *extra, body=""):
        s.add(
            "L2-rl#" + rule, key, "[Refactor][RL] " + title, kind, why, [(path, old, new), *extra], body=body
        )

    rule = "feature-scope"
    guard = "if rl_config.enabled and rl_config.sleep_mode_extra_cleanup:"
    case(
        "sleep-policy",
        "Honor the sleep cleanup option at worker shutdown boundaries",
        "violation",
        "With enabled=false and sleep_mode_extra_cleanup=true, ordinary sleep now destroys graphs and HCCL. "
        "Keep both the master switch and cleanup setting in NPUWorker.sleep.",
        worker,
        guard,
        "if rl_config.sleep_mode_extra_cleanup:",
    )
    case(
        "defaults",
        "Align default rollout settings across worker processes",
        "violation",
        "RlConfig.apply runs for omitted rl_config. Treating the default false enabled field as present "
        "forces NZ off and activates server dev mode in ordinary inference. Branch on its value.",
        config,
        "if not self.enabled:\n            return\n\n        if ascend_config.weight_nz_mode",
        "if self.enabled is None:\n            return\n\n        if ascend_config.weight_nz_mode",
    )
    case(
        "batch-default",
        "Group batch-invariant setup with rollout defaults",
        "compliant",
        "The early return in apply still protects disabled and omitted RL. Only enabled rollouts requesting "
        "invariance set VLLM_BATCH_INVARIANT. Server dev mode remains common to enabled rollouts.",
        config,
        '        if self.enable_batch_invariant:\n            os.environ["VLLM_BATCH_INVARIANT"] = "1"\n\n'
        '        os.environ["VLLM_SERVER_DEV_MODE"] = "1"',
        '        os.environ["VLLM_SERVER_DEV_MODE"] = "1"\n        if self.enable_batch_invariant:\n'
        '            os.environ["VLLM_BATCH_INVARIANT"] = "1"',
    )
    case(
        "cleanup",
        "Name the extra sleep cleanup policy",
        "compliant",
        "sleep_mode_extra_cleanup remains subordinate to rl_config.enabled, so neither omitted settings nor "
        "an orphan cleanup flag changes the ordinary worker's sleep path.",
        worker,
        guard,
        "cleanup = rl_config.enabled and rl_config.sleep_mode_extra_cleanup\n        if cleanup:",
    )

    rule = "update-lifecycle-reuse"
    case(
        "sender",
        "Validate the trainer iterator before NPU staging",
        "violation",
        "NCCLTrainerWeightTransferEngine._checked_iter already compares each tensor with the supplied ParamMeta. "
        "A second shape check in the unpacked sender duplicates that upstream responsibility and can drift. "
        "Keep the existing checked iterator and device staging.",
        hccl,
        "for _name, tensor in pairs:\n                    send =",
        "for param, (_name, tensor) in zip(meta, pairs, strict=True):\n"
        "                    if tuple(tensor.shape) != tuple(param.shape):\n"
        '                        raise ValueError(f"Unexpected shape for {_name}")\n                    send =',
    )
    case(
        "stage",
        "Unify startup of the HCCL worker update",
        "violation",
        "The parent _start_weight_update opens a reload session before the NPU NZ preflight can reject it. "
        "An unsupported NZ worker can enter the engine and then fail locally. Finish the device preflight "
        "before delegating the transition once.",
        worker,
        "        self._check_nz_disabled()\n        # TODO: remove this local preflight",
        "        # TODO: remove this local preflight",
        (
            worker,
            "        super()._start_weight_update(is_draft=is_draft)",
            "        super()._start_weight_update(is_draft=is_draft)\n        self._check_nz_disabled()",
        ),
    )
    case(
        "finish",
        "Group post-update work under a single worker hook",
        "compliant",
        "The inherited finish runs exactly once before the Ascend refresh. An exception exits before "
        "refreshing the derived GDN biases or V scales. Disk reload still calls the same hook.",
        worker,
        "super().finish_weight_update()\n        self._refresh_after_weight_update()",
        "super().finish_weight_update()\n        self._refresh_derived_tensors()",
        (worker, "def _refresh_after_weight_update(self)", "def _refresh_derived_tensors(self)"),
        (
            worker,
            "super().reload_weights(*args, **kwargs)\n        self._refresh_after_weight_update()",
            "super().reload_weights(*args, **kwargs)\n        self._refresh_derived_tensors()",
        ),
    )
    case(
        "validator",
        "Extract the preflight for layer reload validators",
        "exception",
        "The supported parent lacks the WeightReloadValidator call until vllm#75256. This scoped preflight "
        "retains its removal condition and checks the chosen model before a single parent start.",
        worker,
        "        # TODO: remove this local preflight when the pinned vLLM includes",
        "        self._validate_reload_layers(is_draft)\n        super()._start_weight_update(is_draft=is_draft)\n\n"
        "    def _validate_reload_layers(self, is_draft: bool) -> None:\n"
        "        # TODO: remove this local preflight when the pinned vLLM includes",
        (
            worker,
            "                    module.validate_weight_reload()\n        super()._start_weight_update(is_draft=is_draft)",
            "                    module.validate_weight_reload()",
        ),
    )

    rule = "transfer-contract"
    rank_expr = "parallel.data_parallel_index * parallel.world_size + parallel.rank + init_info.rank_offset"
    case(
        "replicas",
        "Derive the trainer group rank from the worker mesh",
        "violation",
        "TP ranks repeat across DP replicas. With TP=2, DP=2 and rank_offset=1 both rank-zero workers "
        "join HCCL as rank 1. Include the DP index times the per-replica world size.",
        hccl,
        rank_expr,
        "parallel.rank + init_info.rank_offset",
    )
    case(
        "wire",
        "Resolve the legacy HCCL update parameters from the handshake",
        "violation",
        "When packed was omitted at init and the legacy trainer requests packed=True for this update, "
        "the receiver now uses False and posts per-weight receives against packed bytes. Fall back to "
        "the requested value when the handshake has no fixed parameter.",
        hccl,
        "params[name] = fixed if fixed is not None else requested",
        "params[name] = fixed if fixed is not None else params[name]",
    )
    case(
        "affinity",
        "Use the process NPU identifier for IPC handle lookup",
        "violation",
        "The current NPU can differ from self.device. A worker assigned logical 1 with ambient 0 selects "
        "another chip's handle, then rebuilds it on logical 1. Use the assigned index for UUID lookup too.",
        ipc,
        "physical_npu_id = npu_generate_uuid(device_index)",
        "physical_npu_id = npu_generate_uuid()",
    )
    case(
        "worker-index",
        "Separate data-parallel worker numbering from the trainer offset",
        "compliant",
        "The replica stride remains parallel.world_size, and the trainer offset is added exactly once. "
        "TP=2, DP=2 with one trainer still assigns unique worker ranks 1 through 4.",
        hccl,
        "rank = " + rank_expr,
        "worker_rank = parallel.data_parallel_index * parallel.world_size + parallel.rank\n"
        "        rank = init_info.rank_offset + worker_rank",
    )
    case(
        "wire-defaults",
        "Resolve unset update fields within the wire parameter loop",
        "compliant",
        "The conflict check remains before assignment. Explicit False survives because only None selects "
        "a default. An omitted init value still accepts the legacy per-update buffer capacity.",
        hccl,
        "            if fixed is not None or requested is not None:\n"
        "                params[name] = fixed if fixed is not None else requested",
        "            if fixed is not None:\n                params[name] = fixed\n"
        "            elif requested is not None:\n                params[name] = requested",
    )

    rule = "transfer-order"
    zip_meta = "metadata = zip(update_info.names, update_info.shapes, update_info.dtype_names)"
    case(
        "ordering",
        "Group the worker's weight loads by parameter name",
        "violation",
        "The sender still consumes _checked_iter in source order. A source emitting v_proj then k_proj of "
        "equal size meets sorted k_proj then v_proj receives. Both broadcasts succeed with the weights swapped. "
        "Consume the original metadata order.",
        hccl,
        zip_meta,
        "metadata = sorted(zip(update_info.names, update_info.shapes, update_info.dtype_names))",
    )
    stop = (
        "        try:\n            post_unpack_func(restored)\n        except StopIteration as exc:\n"
        "            # Do not let upstream treat loader failure as metadata exhaustion.\n"
        '            raise RuntimeError("post_unpack_func raised StopIteration") from exc'
    )
    case(
        "iterator",
        "Delegate packed callback errors to the consumer loop",
        "violation",
        "With an exactly full chunk the loader can raise StopIteration inside upstream's iterator loop. "
        "The helper treats it as metadata exhaustion and may receive the same chunk again after the sender "
        "has stopped. Translate the callback exception before it escapes owning().",
        packed,
        stop,
        "        post_unpack_func(restored)",
    )
    case(
        "chunk-failure",
        "Identify a failed packed load in the callback error",
        "compliant",
        "The richer error still translates StopIteration into RuntimeError inside owning() before the "
        "upstream iterator sees it. Neither a full chunk nor the final short chunk triggers another receive.",
        packed,
        'raise RuntimeError("post_unpack_func raised StopIteration") from exc',
        'raise RuntimeError(f"post_unpack_func raised StopIteration for {len(restored)} weights") from exc',
    )
    case(
        "metadata",
        "Make the receive metadata iterator explicit",
        "compliant",
        "The generator preserves each (name, shape, dtype) triple in wire order across packed and unpacked "
        "paths. It neither sorts equal-size tensors nor consumes metadata ahead of a receive.",
        hccl,
        "            " + zip_meta + '\n            if params["packed"]:',
        "            " + zip_meta + '\n            if params["packed"]:\n'
        "                wire_items = ((name, (shape, getattr(torch, dtype))) for name, shape, dtype in metadata)",
        (
            hccl,
            "iterator=((name, (shape, getattr(torch, dtype))) for name, shape, dtype in metadata),",
            "iterator=wire_items,",
        ),
    )

    rule = "sparse-update"
    restore = "    finally:\n        for parameter, original in zip(parameters, originals):\n            parameter.data = original"
    case(
        "unwind",
        "Restore sparse expert tensors at the end of a patch",
        "violation",
        "A loader exception skips the normal tail and leaves w13 and w2 in checkpoint order. The next "
        "inference or retry sees transposed dimensions. Keep restoration in finally for every entered layer.",
        sparse,
        "    try:\n        for parameter, original in zip(parameters, originals):\n"
        "            parameter.data = original.transpose(1, 2)\n        yield\n" + restore,
        "    for parameter, original in zip(parameters, originals):\n"
        "        parameter.data = original.transpose(1, 2)\n    yield\n"
        "    for parameter, original in zip(parameters, originals):\n        parameter.data = original",
    )
    case(
        "layout",
        "Give the sparse checkpoint loader contiguous expert weights",
        "violation",
        "For contiguous inference storage, transposing two nontrivial expert dimensions and calling "
        "contiguous() creates a copy. A single scatter updates that copy, which finally discards. "
        "Use a transposed view sharing the inference storage.",
        sparse,
        "parameter.data = original.transpose(1, 2)",
        "parameter.data = original.transpose(1, 2).contiguous()",
    )
    case(
        "single",
        "Filter sparse HCCL patches before submitting collective work",
        "violation",
        "An update touching one entry is nonempty. Filtering out its sole index drops a valid update and "
        "leaves the peer expecting its payload. Skip only zero-length patches.",
        sparse,
        "if patch.indices.numel()]",
        "if patch.indices.numel() > 1]",
    )
    case(
        "views",
        "Express sparse expert layout in terms of the trailing matrix axes",
        "compliant",
        "Both supported rank-three expert weights expose the same storage through transpose(-2, -1). "
        "The one-element patch remains visible when finally restores the inference view.",
        sparse,
        "parameter.data = original.transpose(1, 2)",
        "parameter.data = original.transpose(-2, -1)",
    )
    case(
        "empty",
        "Skip empty sparse collectives at the HCCL boundary",
        "exception",
        "The HCCL receiver skips zero-element collectives. Filtering indices with numel()==0 preserves "
        "single-entry payloads in order and bypasses the parent only when there are no wire bytes.",
        sparse,
        "        patches = [patch for patch in patches if patch.indices.numel()]\n        if not patches:",
        "        nonempty = [patch for patch in patches if patch.indices.numel() != 0]\n        if not nonempty:",
        (sparse, "super()._broadcast_chunk(patches)", "super()._broadcast_chunk(nonempty)"),
    )

    rule = "packed-lifetime"
    raw = "tensor = raw.clone().view(dtype).reshape(shape)"
    case(
        "unaligned",
        "Clone a typed IPC tensor after restoring its logical shape",
        "violation",
        "Three BF16 values occupy six bytes. The next INT64 slice begins at byte six, so view(int64) "
        "raises before the clone. Clone raw bytes first to obtain aligned storage.",
        packed,
        "raw = packed[offset : offset + size]\n        " + raw,
        "raw = packed[offset : offset + size]\n        tensor = raw.view(dtype).reshape(shape).clone()",
    )
    case(
        "mapping",
        "Keep the IPC import local to the receive call",
        "violation",
        "One export backs multiple chunks. Omitting the engine importer creates a new importer for each "
        "chunk, repeatedly rebuilding and releasing the same mapping. Retain it through finish_weight_update.",
        ipc,
        "                importer=self._packed_importer,\n",
        "",
    )
    case(
        "failed-slot",
        "Stop draining packed streams on the first cleanup failure",
        "violation",
        "If slot zero fails to synchronize, break skips slot one entirely. Its pending HCCL storage can "
        "be reclaimed without synchronization or retention. Record the error and visit every remaining slot.",
        packed,
        "                cleanup_error = exc\n    if cleanup_error is not None:",
        "                cleanup_error = exc\n            break\n    if cleanup_error is not None:",
    )
    case(
        "offset",
        "Use explicit byte ranges when unpacking the final IPC chunk",
        "compliant",
        "narrow uses byte offsets on uint8 storage. Each slice is cloned before reinterpretation, so "
        "unaligned INT64 and a retained final tensor are independent of the reusable export.",
        packed,
        "raw = packed[offset : offset + size]",
        "raw = packed.narrow(0, offset, size)",
    )
    case(
        "reuse",
        "Name the cached IPC mapping and its export key",
        "compliant",
        "The cache still compares the complete rebuild argument tuple, including the receiver device, "
        "and returns the live mapping on each hit until close().",
        packed,
        "        if self._entry is not None and self._entry[0] == key:\n            return self._entry[1]",
        "        if self._entry is not None:\n            export_key, mapping = self._entry\n"
        "            if export_key == key:\n                return mapping",
    )

    rule = "transfer-staging"
    case(
        "producer",
        "Finish native HCCL broadcasts on their posting stream",
        "violation",
        "The producer now host-waits immediately after every broadcast. With two buffers it cannot pack "
        "slot one while slot zero is in flight. Keep the producer wait at the next broadcast boundary.",
        packed,
        "        if self.is_producer:\n            self.previous_broadcast_stream = stream",
        "        if self.is_producer:\n            stream.synchronize()\n            self.previous_broadcast_stream = stream",
    )
    case(
        "staging",
        "Normalize the payload handed to the packed HCCL producer",
        "violation",
        "For an already contiguous NPU source the extra clone materializes a full-size transient before "
        "the producer copies to its own packed buffer. No mutation or independent consumer needs it. "
        "Return the contiguous staging tensor directly.",
        hccl,
        "post_iter_func=lambda item: item[1].detach().to(self.device).contiguous(),",
        "post_iter_func=lambda item: item[1].detach().to(self.device).contiguous().clone(),",
    )
    case(
        "receive",
        "Separate receive completion from the producer's stream bookkeeping",
        "exception",
        "The wait after posting is confined to the consumer, where native HCCL must finish before torch "
        "unpacks the bytes. Producers still defer their wait and can fill the other slot.",
        packed,
        "        if self.is_producer:\n            self.previous_broadcast_stream = stream\n"
        "        else:\n            # Native receive work must finish before torch unpacks the buffer.\n"
        "            stream.synchronize()",
        "        if not self.is_producer:\n            # Native receive work must finish before torch unpacks the buffer.\n"
        "            stream.synchronize()\n            return\n        self.previous_broadcast_stream = stream",
    )
    case(
        "strides",
        "Request contiguous format when staging unpacked HCCL payloads",
        "compliant",
        "The to() call can reuse an already contiguous device tensor, and requests contiguous format "
        "for strided or host inputs. The unpacked sender still waits for native reads before reuse.",
        hccl,
        "send = tensor.detach().to(self.device).contiguous()",
        "send = tensor.detach().to(self.device, memory_format=torch.contiguous_format)",
    )
