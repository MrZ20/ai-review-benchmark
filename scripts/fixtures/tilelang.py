"""TileLang fixtures for the C1 indexer, Qwen GDN and Kimi KDA."""


def build(s):
    root = "vllm_ascend/ops/tilelang/"
    adapter = root + "gdn_recoverssm_adapter.py"
    kda = root + "kimi/kda_recoverssm.py"
    gdn = root + "gdn_recoverssm/verify.py"
    jit = root + "gdn_recoverssm/_jit.py"
    restore = root + "restore_candidate_indices.py"
    compact = root + "candidate_compact_lengths.py"
    attn = "vllm_ascend/attention/gdn.py"
    indexer = "vllm_ascend/models/deepseek_v41/indexer.py"
    tests = "tests/e2e/nightly/single_node/ops/tilelang/test_kda_recoverssm.py"
    compact_tests = (
        "tests/e2e/nightly/single_node/ops/singlecard_ops/tilelang/test_candidate_compact_lengths.py"
    )

    def add(rule, *args, **kwargs):
        s.add("L2-tilelang#" + rule, *args, **kwargs)

    chunked = "kernels is not None and kernels.can_use_chunked_verify(q, k, checkpoint_state, spec_query_len)"
    add(
        "dispatch-contract",
        "commit-eligibility",
        "[Refactor] Reuse the resolved GDN kernel set for Verify",
        "violation",
        "A5 MTP3 with FP32 checkpoints has a valid TileLang Commit set but requires Triton Verify. Testing only that the set exists sends it to verify(), which rejects the layout. Restore the check on the actual Q/K and checkpoint views before choosing either implementation.",
        [(adapter, chunked, "kernels is not None")],
    )
    done = "            commit_conv=commit_conv,\n        )\n        return\n    plan = context.commit_plan"
    add(
        "dispatch-contract",
        "commit-common-tail",
        "[Refactor] Share GDN plan handling after the backend call",
        "violation",
        "When commit_layout is bound, kernels.commit writes the accepted records and potentially convolution history. Falling through to prepare_commit_plan and _triton_commit applies the same transition again. Exit after successful TileLang Commit so only an unbound layout uses Triton.",
        [(adapter, done, done.replace("        return\n", ""))],
    )
    add(
        "dispatch-contract",
        "dynamic-view",
        "[Refactor] Separate GDN layout eligibility from backend selection",
        "compliant",
        "An eligible aligned BF16 view still launches Chunked Verify once. A misaligned view or FP32 checkpoint selects the dense-head Triton adapter before any write, retaining the output-buffer policy.",
        [(adapter, "    if " + chunked + ":", "    use_chunked = " + chunked + "\n    if use_chunked:")],
    )
    hit = "            if result is not None:\n                return result"
    add(
        "dispatch-contract",
        "inplace-success",
        "[Refactor] Reuse the caller's Verify destination on success",
        "compliant",
        "KDAParallelVerify only accepts the supplied output and returns it after a completed launch. Returning that same object on success preserves aliasing. A declined launch still falls through to exactly one Triton call before any state was changed.",
        [(kda, hit, hit.replace("return result", "return out"))],
    )

    call = "    restore_candidate_indices_(output, candidates, compact, block_size)"
    imp = "    from vllm_ascend.ops.tilelang.restore_candidate_indices import restore_candidate_indices_"
    add(
        "eligibility-ownership",
        "direct-jit",
        "[Refactor] Bind the index restoration kernel next to sparse TopK",
        "violation",
        "DeepSeek V4.1 _sparse_select now calls the TileLang JIT factory directly and supplies the specialization tuple. Any new offset or tiling choice in the public operator can diverge. Restore the call through restore_candidate_indices_.",
        [
            (indexer, imp, imp + "inplace_tl"),
            (
                indexer,
                call,
                "    restore = restore_candidate_indices_inplace_tl(output.shape[1], candidates.shape[1], block_size, False)\n    restore(output, candidates, compact)",
            ),
        ],
    )
    flag = '        use_tilelang = use_recoverssm and uses_tilelang_gdn_recovery(getattr(self, "vllm_config", None))'
    add(
        "eligibility-ownership",
        "window-copy",
        "[Refactor] Filter GDN recovery windows before packing QKV",
        "violation",
        "The attention backend now repeats the exact 2/3/4 window list already owned by _use_tilelang via uses_tilelang_gdn_recovery. Extending the adapter's window set would warm a newly supported variant that this branch still excludes. Keep only the shared selector at this stage.",
        [
            (
                attn,
                flag,
                flag.replace("use_recoverssm and", "use_recoverssm and self.num_spec + 1 in (2, 3, 4) and"),
            )
        ],
    )
    add(
        "eligibility-ownership",
        "layout-facts",
        "[Refactor] Name the GDN layout choice before splitting projections",
        "exception",
        "Preparation needs the shared selector to decide whether strided QKV views are allowed. The adapter later checks the actual storage offsets and checkpoint strides. Those facts do not exist at the earlier stage, so both decisions belong here.",
        [
            (
                attn,
                flag,
                flag.replace(
                    "use_recoverssm and uses_tilelang_gdn_recovery",
                    "False\n        if use_recoverssm:\n            use_tilelang = uses_tilelang_gdn_recovery",
                ),
            )
        ],
    )
    add(
        "eligibility-ownership",
        "bound-factory",
        "[Refactor] Bind the restore executable in its operator wrapper",
        "compliant",
        "The JIT factory is now explicitly named inside the operator, where the static widths, offset mode and block size already belong. The indexer continues to pass the same views through the public wrapper.",
        [
            (
                restore,
                "    restore_candidate_indices_inplace_tl(indices.shape[1], candidates.shape[1], block_size, has_offset)(\n        indices, candidates, offsets\n    )",
                "    restore = restore_candidate_indices_inplace_tl(indices.shape[1], candidates.shape[1], block_size, has_offset)\n    restore(indices, candidates, offsets)",
            )
        ],
    )

    chunks = "T.ceildiv(topk_tokens, block)"
    add(
        "kernel-design",
        "partial-chunk",
        "[Performance] Compute C1 restoration tasks with integer division",
        "violation",
        "The documented index view allows 2056 columns at an eight-element-aligned row pitch. With block=2048, integer division schedules one chunk and never restores the final eight indices. Use ceildiv and the existing partial-copy length.",
        [(restore, chunks, "T.max(1, topk_tokens // block)")],
    )
    load = '        lines.append(f"    vlds(vk, kp, {t * 128}, NORM);")'
    store = '        lines.append(f"    vsts(vk, kop, {t * 128}, NORM_B16, pg16);")'
    add(
        "kernel-design",
        "unroll-pack",
        "[Performance] Pair BF16 record loads in the KDA pack helper",
        "violation",
        "The new register and vlds/vsts instructions expand handwritten PTO code. _make_record_pack_source feeds kda_pack_records through T.import_source and the BF16 T.call_extern path. Replace the new device work with public TileLang primitives.",
        [
            (
                kda,
                '        "    pto::RegTensor<bfloat16_t> vk;",\n    ]\n    for t in range(window_size):\n'
                + load
                + "\n"
                + store,
                '        "    pto::RegTensor<bfloat16_t> vk, vk_next;",\n    ]\n    for t in range(0, window_size, 2):\n'
                + load
                + '\n        if t + 1 < window_size:\n            lines.append(f"    vlds(vk_next, kp, {(t + 1) * 128}, NORM);")\n'
                + store
                + '\n        if t + 1 < window_size:\n            lines.append(f"    vsts(vk_next, kop, {(t + 1) * 128}, NORM_B16, pg16);")',
            )
        ],
    )
    add(
        "kernel-design",
        "dsl-count",
        "[Refactor] Name the SIMD candidate lane indices",
        "compliant",
        "The computation uses public T.simd.vci and vcmps within T.SimdVF. The shifted vector index keeps the final partial vector masked, and each task still stores only its owned rows.",
        [
            (
                compact,
                '                            in_bounds = T.simd.vcmps(T.simd.vci(col, T.int32), topk_blocks, full, "lt")',
                '                            lanes = T.simd.vci(col, T.int32)\n                            in_bounds = T.simd.vcmps(lanes, topk_blocks, full, "lt")',
            )
        ],
    )
    add(
        "kernel-design",
        "legacy-caller",
        "[Refactor] Compute KDA projection pair counts with ceildiv",
        "exception",
        "T.ceildiv gives the same pair count on odd and even request/head products. The nearby imported device helpers predate this change and neither their contents nor call sites are extended.",
        [(kda, "pairs_total = (total_tasks + 1) // 2", "pairs_total = T.ceildiv(total_tasks, 2)")],
    )

    reserve = "        self._workspace()\n        self._output_buffer()"
    fetch = "        probes, projected = self._workspace()"
    add(
        "write-ownership",
        "slot-sharing",
        "[Performance] Retain KDA scratch views on the Verify owner",
        "violation",
        "The constructor resolves persistent scratch for its current execution slot. Caching those tensors on the layer bypasses lane and ubatch selection, so concurrent slots can overwrite the same probes or projections during graph replay. Fetch per launch from the workspace manager.",
        [
            (kda, reserve, reserve.replace("self._workspace()", "self.scratch = self._workspace()")),
            (kda, fetch, fetch.replace("self._workspace()", "self.scratch")),
        ],
    )
    record = "record = page * rs_strides[0] + h * rs_strides[1] + t * rs_strides[2]"
    add(
        "write-ownership",
        "record-slot",
        "[Refactor] Index recovery records by the local verification row",
        "violation",
        "With two scheduled requests mapped to pages [3, 1], row zero writes page zero instead of page three. Commit subsequently reads stale deltas and keys from page three. Address the replay record by the validated page ID, preserving the null slot.",
        [(gdn, record, record.replace("page *", "row *"))],
    )
    add(
        "write-ownership",
        "slot-slice",
        "[Refactor] Derive KDA workspace slices from the active vector count",
        "compliant",
        "Both scratch views still come from the current workspace slot and expose exactly two vector subcores per active Cube core. cores is capped by the reserved cube_cores and neither slice reallocates storage.",
        [
            (kda, fetch, fetch + "\n        active_vectors = cores * VERIFY_SUBCORES"),
            (
                kda,
                "probes[: cores * VERIFY_SUBCORES],\n            projected[: cores * VERIFY_SUBCORES],",
                "probes[:active_vectors],\n            projected[:active_vectors],",
            ),
        ],
    )
    add(
        "write-ownership",
        "scoped-output",
        "[Refactor] Borrow KDA output by narrowing the token dimension",
        "exception",
        "The owner validates the requested token count against capacity times window. narrow returns a view into the same retained slot. The model consumes the result before the next layer borrows that slot, so a private allocation is unnecessary.",
        [
            (
                kda,
                "return self._output_buffer()[:, : value.shape[1]]",
                "return self._output_buffer().narrow(1, 0, value.shape[1])",
            )
        ],
    )

    reduce = "accumulator = T.simd.vadd(accumulator, tokens, full)"
    add(
        "numerics",
        "reset-lanes",
        "[Refactor] Simplify candidate length vector accumulation",
        "violation",
        "With 128 candidates and visible tokens in the first 64 only, replacing the running sum with the current vector erases every earlier contribution. The scalar reduction then returns zero. Initialize once per row and preserve the previous accumulator for each vector.",
        [(compact, reduce, "accumulator = tokens")],
    )
    gemm = "T.gemm(probes_l1, state_l1, projection_l0c, transpose_B=True, clear_accum=True)"
    add(
        "numerics",
        "carry-projection",
        "[Performance] Reuse the projection accumulator across GDN waves",
        "violation",
        "Each wave projects a different request/head pair, and this is its first and only GEMM into projection_l0c. Disabling initialization includes the last wave's projection or uninitialized contents before dual_copy. Clear the accumulator for every independent projection.",
        [(gdn, gemm, gemm.replace("clear_accum=True", "clear_accum=False"))],
    )
    add(
        "numerics",
        "exact-counts",
        "[Test] Compare visible token counts as integer tensors",
        "compliant",
        "The oracle sums individually clamped PyTorch contributions and masks negative candidates independently. The replacement checks dtype and exact integer equality after each changed replay, so an off-by-one count still fails.",
        [
            (
                compact_tests,
                "        torch.testing.assert_close(compact.cpu(), expected_compact, rtol=0, atol=0)",
                "        assert compact.dtype == expected_compact.dtype\n        assert torch.equal(compact.cpu(), expected_compact)",
            )
        ],
    )

    check = "        if key not in self._compiled_cache and torch.npu.is_current_stream_capturing():\n            return None\n        return self._get_or_compile(key)"
    add(
        "warmup-and-specialization",
        "capture-compile",
        "[Refactor] Route KDA executor lookup through the base cache",
        "violation",
        "An unwarmed record dtype or index stride during ACL capture now enters _get_or_compile, which compiles on a miss. Preserve the pre-launch decline so the prepared fallback can run without changing state or compiling TileLang inside capture.",
        [
            (
                kda,
                "        # A missing specialization must never compile while ACL is capturing.\n" + check,
                "        return self._get_or_compile(key)",
            )
        ],
    )
    memo = (
        "        if self._jit is None:\n            self._jit = self._build_jit()\n        return self._jit"
    )
    add(
        "warmup-and-specialization",
        "factory-per-call",
        "[Refactor] Let the TileLang factory manage GDN executable caching",
        "violation",
        "Every _build_jit call creates a fresh decorated JIT object. Its native call cache lacks the key populated by registry warmup, causing capture-time launch checks to fail. Reuse the device-local object's JIT implementation.",
        [(jit, memo, "        return self._build_jit()")],
    )
    add(
        "warmup-and-specialization",
        "tilelang-availability",
        "[Refactor] Load the KDA compiler with the operator module",
        "violation",
        "The KDA module is importable in CPU dispatch tests and in workers without the optional compiler. An unconditional tilelang import now fails before HAS_TILELANG can decline the path. Keep compiler loading inside the worker-side compile method.",
        [
            (kda, "import torch\n", "import tilelang\nimport torch\n"),
            (kda, "        import tilelang\n\n        layout = self.layout", "        layout = self.layout"),
        ],
    )
    add(
        "warmup-and-specialization",
        "cache-first",
        "[Performance] Return a warmed KDA executor before testing capture state",
        "compliant",
        "The device check still runs before cache access, even for hits. The lookup reads the identical _compiled_cache entry populated by compile(key), while a miss during capture still declines before any state mutation.",
        [
            (
                kda,
                check,
                "        if key in self._compiled_cache:\n            return self._compiled_cache[key]\n        if torch.npu.is_current_stream_capturing():\n            return None\n        return self._get_or_compile(key)",
            )
        ],
    )
    add(
        "warmup-and-specialization",
        "dedupe-layout",
        "[Refactor] Reuse GDN JIT state through a local reference",
        "exception",
        "The first call lazily constructs the single decorated implementation. All later warmup and runtime calls return that same object. Multiple stride and dtype keys can safely specialize it without a new JIT object per variant.",
        [
            (
                jit,
                memo,
                "        impl = self._jit\n        if impl is None:\n            impl = self._build_jit()\n            self._jit = impl\n        return impl",
            )
        ],
    )

    tile = "rows_per_tile = min(8, max(1, 8192 // candidate_width))"
    add(
        "performance-evidence",
        "cold-start",
        "[Performance] Reduce C1 candidate counting latency with smaller row tiles",
        "violation",
        "The claimed improvement compares first use of the old kernel to a cache hit on the new one. Tiling changes the generated program, so separate cold compilation, artifact restoration, and synchronized steady-state timings on the same 950 input. No regression follows just from tile size.",
        [(compact, tile, tile.replace("min(8", "min(4"))],
        body="The first request with the previous kernel takes longer than a repeated request with the smaller tile. Based on this comparison the new layout improves steady-state latency.",
    )
    add(
        "performance-evidence",
        "memory-scope",
        "[Doc] Document KDA Verify scratch accounting for benchmarks",
        "compliant",
        "The formula covers the two retained FP32 buffers and the BF16 output per execution slot. The procedure distinguishes compilation, cache restoration and synchronized steady execution, with no unverified speedup claim.",
        [
            (
                root + "docs/kda_recoverssm.md",
                s.read(root + "docs/kda_recoverssm.md").splitlines()[0],
                s.read(root + "docs/kda_recoverssm.md").splitlines()[0]
                + """

## Benchmark accounting

Measure cold compilation and fresh-process cache restoration separately.
Compare warmed Verify against the Triton fallback with the same request
lengths, head count, record dtype and Ascend 950 device. Synchronize before
and after each timed loop. Report retained bytes per workspace slot for both
FP32 buffers (2 × cube cores × 2 subcores × 2 slots × PROBE_ROWS × 128 × 4)
and the BF16 output (capacity × window × heads × 128 × 2).""",
            )
        ],
    )

    guards = 'pytest.mark.skipif(not (HAS_TILELANG and is_950()), reason="requires TileLang on Ascend 950")'
    add(
        "delivery-evidence",
        "hardware-guard",
        "[Test] Collect KDA replay cases wherever TileLang is installed",
        "violation",
        "An A2 or A3 worker can have the package installed while lacking the 950 kernel target. Collection now proceeds to an unsupported device launch. Restore the module-level package and device guards.",
        [(tests, guards, 'pytest.mark.skipif(not HAS_TILELANG, reason="requires TileLang")')],
    )
    add(
        "delivery-evidence",
        "fallback-observer",
        "[Test] Simplify KDA capture miss verification",
        "violation",
        "The updated test checks replay numerics but never observes fallback dispatch. A silent TileLang launch or duplicate fallback can produce the same result. Retain the wrapping spy, exact count and strided beta assertion.",
        [
            (
                tests,
                '    fallback = Mock(wraps=kda_verify._fallback_verify)\n    monkeypatch.setattr(kda_verify, "_fallback_verify", fallback)\n',
                "",
            ),
            (
                tests,
                '    fallback.assert_called_once()\n    assert fallback.call_args.args[4] is case.call["raw_beta"]\n',
                "",
            ),
        ],
    )
    add(
        "delivery-evidence",
        "odd-heads",
        "[Test] Cover an odd-head BF16 KDA graph bucket",
        "compliant",
        "The existing guarded NPU table gains an odd head count with BF16 records and a short window. Compile and fallback are forbidden after warmup, executor keys are traced and the independent recurrence checks records after changed replays.",
        [
            (
                tests,
                "        (8, 3, 2, torch.float32),",
                "        (8, 3, 2, torch.float32),\n        (4, 3, 1, torch.bfloat16),",
            )
        ],
    )
