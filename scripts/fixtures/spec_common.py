"""Review boundaries shared by the Ascend speculative decoding adapters."""


def build(s):
    base = "vllm_ascend/worker/v2/spec_decode/"
    ar = base + "target_dependent_ar/speculator.py"
    head = base + "lmhead_tp_utils.py"
    meta = base + "draft_metadata.py"
    flash = base + "dflash/speculator.py"
    tests = "tests/ut/worker/v2/test_lmhead_tp_utils.py"

    def add(rule, *args, **kwargs):
        s.add("L2-speculative-decoding-common#" + rule, *args, **kwargs)

    label = 'f"lmhead TP does not support {type(self).__name__}: its draft "'
    diagnostic = (
        head,
        label,
        'f"Cannot align draft logits for {type(self).__name__} with lmhead TP: its draft "',
    )
    steps = "num_speculative_tokens=num_speculative_tokens,"
    add(
        "baseline",
        "diagnostics",
        "[Refactor] Clarify the draft alignment error message",
        "violation",
        "The unrelated change to AR proposal turns an explicit zero into the configured K. At vLLM cd32c411e0 TargetDependentARSpeculator.propose uses None for the default and zero for KV-only prefill. Keep zero intact and scope this patch to the diagnostic.",
        [
            diagnostic,
            (ar, steps, "num_speculative_tokens=num_speculative_tokens or self.num_speculative_steps,"),
        ],
        body="Make initialization errors identify the drafter that cannot align LM-head rows.",
    )
    add(
        "baseline",
        "focused",
        "[Refactor] Explain why the draft head cannot align logits",
        "compliant",
        "The unsupported class still raises in the mixin before draft sampling. The diagnostic retains its type name for existing callers and tests, with no proposal or sampling change.",
        [diagnostic],
        body="Explain the collective alignment requirement where support is checked.",
    )
    add(
        "baseline",
        "dflash-rows",
        "[Refactor] Describe how the draft head trims its collective output",
        "violation",
        "The patch claims to document cropping but changes its upper bound. The pinned DFlash sampler can submit K rows per request. With K=3 and max_num_reqs=8, four requests require 12 logits and the new slice loses four. Restore the original input row count.",
        [
            (
                head,
                "return logits[:num_logits]",
                "# Only one draft result is needed per request.\n        return logits[: min(num_logits, self.max_num_reqs)]",
            )
        ],
        body="Document the existing convention of returning one logit row for each draft request.",
    )

    pad = """padded = lmhead_tp_pad_rows(
            hidden_states,
            getattr(self, "_lmhead_pad_size", None) or self._lmhead_tp_max_num_logits(),
            "max_num_reqs * (num_speculative_steps + 1)",
        )"""
    bound = 'capacity = getattr(self, "_lmhead_pad_size", None) or self._lmhead_tp_max_num_logits()'
    align = """padded = lmhead_tp_pad_rows(hidden_states, capacity, "draft LM-head row capacity")"""
    add(
        "minimal-change",
        "local-padding",
        "[Refactor] Align draft hidden states at logits computation",
        "violation",
        "The shared lmhead_tp_pad_rows already handles 2-D tensors, overrun and exact capacity. Reimplementing it locally also allocates a new tensor at equal capacity and loses the common overrun diagnostic. Reuse the primitive with the effective capacity.",
        [
            (
                head,
                pad,
                bound
                + """
        if num_logits > capacity:
            raise ValueError("Too many draft rows")
        padded = torch.nn.functional.pad(hidden_states, (0, 0, 0, capacity - num_logits))""",
            )
        ],
    )
    add(
        "minimal-change",
        "capacity-message",
        "[BugFix] Name the effective draft bound in row overflow diagnostics",
        "compliant",
        "A synchronized MTP request bound can be smaller than the static product. Naming the bound at the existing shared padding call fixes the message for both sources without changing the sampler signature or allocation policy.",
        [(head, pad, bound + "\n        " + align)],
    )
    add(
        "minimal-change",
        "metadata-alias",
        "[Performance] Reuse nested MLA decode state in draft prefill",
        "violation",
        "Copying the outer MLA record leaves decode aliased to the target. Replacing actual_seq_lengths_q after clipping draft padding then changes the target graph update too. Keep the shallow copy of decode only on the changed path.",
        [(ar, "            draft_metadata[name].decode = copy(metadata.decode)\n", "")],
    )
    add(
        "minimal-change",
        "copy-on-write",
        "[Performance] Delay copying prefill metadata until a draft offset changes",
        "compliant",
        "No clipped offsets means prefill can read the original mapping. On the first change this copies the mapping and still isolates both metadata levels, preserving target offsets and the shared block tables.",
        [
            (ar, "draft_metadata = attn_metadata.copy()", "draft_metadata = attn_metadata"),
            (
                ar,
                "            draft_metadata[name] = copy(metadata)",
                """            if draft_metadata is attn_metadata:
                draft_metadata = attn_metadata.copy()
            draft_metadata[name] = copy(metadata)""",
            ),
        ],
    )

    count = "num_reqs = active_draft_request_count(self)\n\n        draft_attn_metadatas ="
    add(
        "ownership",
        "read-private",
        "[Refactor] Resolve draft replay rows next to step initialization",
        "violation",
        "The AR caller now reads a private publication field and recreates the fallback to the target input batch. active_draft_request_count already owns presence, zero and fallback semantics. Use it consistently with the other replay consumers.",
        [
            (
                ar,
                count,
                """num_reqs = getattr(self, "_draft_metadata_num_reqs", None)
        if num_reqs is None:
            num_reqs = self.input_batch.num_reqs

        draft_attn_metadatas =""",
            )
        ],
    )
    validate = "if not self.context_kv_only:\n            self._lmhead_tp_validate_draft_sampling()"
    add(
        "ownership",
        "head-policy",
        "[Refactor] Validate DFlash vocabulary reduction during setup",
        "violation",
        "The sampling mixin owns support and local argmax eligibility. This caller rejects local reduction even when LM-head TP is off and bypasses the owner's enable check. Only exclude context-only workers here, then delegate.",
        [
            (
                flash,
                validate,
                """if not self.context_kv_only:
            if self.use_local_argmax_reduction:
                raise NotImplementedError("DFlash requires a global vocabulary")
            self._lmhead_tp_validate_draft_sampling()""",
            )
        ],
    )
    add(
        "ownership",
        "count-provider",
        "[Refactor] Keep draft replay fallback lazy",
        "compliant",
        "The prepared count still wins when it is zero or smaller than the target dummy batch. Only the common accessor reads private state and only a missing publication consults input_batch.",
        [
            (
                meta,
                "if num_reqs is None:\n        num_reqs = speculator.input_batch.num_reqs\n    return num_reqs",
                "return speculator.input_batch.num_reqs if num_reqs is None else num_reqs",
            )
        ],
    )

    context = 'elif previous is None and lmhead_tp_enable() and self.method == "mtp":'
    oversized = """elif (
            previous is None
            and lmhead_tp_enable()
            and self.method == "mtp"
            and self.num_speculative_steps >= 2
            and (dp_sync is None or getattr(dp_sync, "num_reqs", 0))
            and self.max_num_reqs % 2 == 0
        ):"""
    add(
        "oversized-conditional",
        "outer-scope",
        "[Performance] Select compact draft padding for grouped requests",
        "violation",
        "The context combines scope ownership, LM-head support, speculative width, request parity and current occupancy. One-step MTP and odd capacities still need the same DP agreement, while idle ranks already have a one-row floor. Drop width, parity and occupancy predicates and retain the independent DCP capacity choice.",
        [(head, context, oversized)],
    )
    add(
        "oversized-conditional",
        "extracted",
        "[Refactor] Move compact MTP row selection into a predicate",
        "violation",
        "Expanding the helper exposes one bundled decision across two sites. The number of draft steps, even request capacity and truthiness of a shared count do not establish whether one row per request is valid. Remove all three restrictions and let the DCP branch decide the bound.",
        [
            (
                head,
                "    @contextmanager",
                """    def _compact_draft_rows(self, dp_sync):
        if self.num_speculative_steps < 2 or self.max_num_reqs % 2:
            return False
        return dp_sync is None or bool(getattr(dp_sync, "num_reqs", 0))

    @contextmanager""",
            ),
            (head, context, context[:-1] + " and self._compact_draft_rows(dp_sync):"),
        ],
    )
    add(
        "oversized-conditional",
        "two-filters",
        "[Refactor] Limit draft offset updates to selected MLA batches",
        "violation",
        "Both new filters need correction. The outer condition couples MLA type and decode presence to request parity and block-table availability. The inner one couples overflow to minimum batch size and final offset parity. A single real decode with padded offsets still needs clipping. Keep the original type, decode, nonempty and overflow checks.",
        [
            (
                ar,
                "if not isinstance(metadata, AscendMLAMetadata) or metadata.decode is None:",
                """if (
                not isinstance(metadata, AscendMLAMetadata)
                or metadata.decode is None
                or metadata.num_decode_tokens % 2
                or metadata.decode.block_table is None
            ):""",
            ),
            (
                ar,
                "if not query_ends or query_ends[-1] <= metadata.num_decode_tokens:",
                "if not query_ends or query_ends[-1] <= metadata.num_decode_tokens or len(query_ends) < 3 or query_ends[-1] % 2:",
            ),
        ],
    )
    add(
        "oversized-conditional",
        "decode-scope",
        "[Refactor] Make the MLA decode guard explicit before clipping",
        "exception",
        "The independent guards protect distinct accesses. Non-MLA metadata need not expose decode, prefill-only MLA has no decode object and an empty offset list has no last item. Clipping remains conditional on actual overflow.",
        [
            (
                ar,
                "if not isinstance(metadata, AscendMLAMetadata) or metadata.decode is None:",
                """if not isinstance(metadata, AscendMLAMetadata):
                continue
            if metadata.decode is None:""",
            )
        ],
    )
    add(
        "oversized-conditional",
        "interval",
        "[Refactor] Normalize synchronized MTP capacity to the valid interval",
        "compliant",
        "Both bounds constrain one quantity at its owner. Idle collectives require a positive row count and the scheduler limits the largest legal bucket. The expression is valid for any step width and positive maximum.",
        [(head, "min(pad_size, max(1, int(request_bound)))", "max(1, min(int(request_bound), pad_size))")],
    )

    qlens = "query_lens_list = [(i + 1) * speculator.num_query_per_req for i in range(num_reqs_padded)]"
    add(
        "configuration-specific-optimization",
        "fixed-width",
        "[Performance] Precompute cumulative lengths for four-query drafts",
        "violation",
        "A width of four has no exclusive backend requirement. Widths three and five follow the same uniform-query formula. Remove the duplicate branch and use a range with the actual stride for all widths.",
        [
            (
                meta,
                qlens,
                """if speculator.num_query_per_req == 4:
        query_lens_list = list(range(4, 4 * (num_reqs_padded + 1), 4))
    else:
        """
                + qlens,
            )
        ],
    )
    add(
        "configuration-specific-optimization",
        "single-bucket",
        "[Performance] Specialize the eight-request MTP bucket",
        "violation",
        "An eight-request batch can already use the same synchronized clamp as adjacent sizes. The fast path only avoids the generic calculation for a particular benchmark shape and has no separate collective requirement. Remove it.",
        [
            (
                head,
                "if request_bound is not None:",
                """if request_bound == 8 and pad_size >= 8:
                    pad_size = 8
                elif request_bound is not None:""",
            )
        ],
    )
    add(
        "configuration-specific-optimization",
        "stride",
        "[Refactor] Build cumulative draft query lengths with a strided range",
        "compliant",
        "The stride comes from the speculator's positive query width. The same construction yields exactly one endpoint per padded request, including an empty list at zero rows, across DFlash and DSpark widths.",
        [
            (
                meta,
                qlens,
                """width = speculator.num_query_per_req
    query_lens_list = list(range(width, (num_reqs_padded + 1) * width, width))""",
            )
        ],
    )
    dcp = "if self.vllm_config.parallel_config.decode_context_parallel_size == 1:"
    add(
        "configuration-specific-optimization",
        "dcp",
        "[Refactor] Name the request-bound eligibility check in MTP",
        "exception",
        "A DCP size of one is an existing compatibility boundary for shrinking the group-wide collective to one row per request. DCP peers keep the conservative bound. This preserves the actual distributed layout constraint across request counts.",
        [
            (
                head,
                dcp,
                """single_context_rank = self.vllm_config.parallel_config.decode_context_parallel_size == 1
            if single_context_rank:""",
            )
        ],
    )

    add(
        "redundant-validation",
        "preflight",
        "[BugFix] Check draft logits against the synchronized request budget",
        "violation",
        "lmhead_tp_pad_rows checks the same row count against the same bound before allocation. No mutation intervenes. Remove the preflight and let the shared primitive retain the canonical error.",
        [
            (
                head,
                pad,
                bound
                + """
        if num_logits > capacity:
            raise ValueError("Draft rows exceed the group-agreed capacity")
        """
                + align,
            )
        ],
    )
    store = "if cache is not None:\n        cache[key] = result"
    add(
        "redundant-validation",
        "cache-miss",
        "[Refactor] Preserve an existing host length entry on insertion",
        "violation",
        "The per-proposal cache returns immediately on a hit, and this straight-line preparation never publishes an intervening entry. Rechecking membership here cannot protect an existing value. Keep only the no-cache check.",
        [(meta, store, "if cache is not None and key not in cache:\n        cache[key] = result")],
    )
    add(
        "redundant-validation",
        "no-cache",
        "[Refactor] Make uncached draft length preparation explicit",
        "exception",
        "Preparation outside a proposal scope may have no host-length dictionary. A populated dictionary can miss a new window step. The no-cache and cache-hit checks protect different reachable states and the miss result must still be saved.",
        [
            (
                meta,
                store + "\n    return result",
                "if cache is None:\n        return result\n    cache[key] = result\n    return result",
            )
        ],
    )
    add(
        "redundant-validation",
        "restore",
        "[Refactor] Restore draft request state at the end of each scope",
        "compliant",
        "Each scope owns a count, but only a scope that reset FIA lengths owns the cache. Restoring in reverse order inside finally preserves the outer state even on replay failure and avoids touching the cache on AR.",
        [
            (
                meta,
                """        speculator._draft_metadata_num_reqs = previous_count
        if reset_fia_lengths:
            speculator._proposal_host_lengths = previous_lengths""",
                """        if reset_fia_lengths:
            speculator._proposal_host_lengths = previous_lengths
        speculator._draft_metadata_num_reqs = previous_count""",
            )
        ],
    )

    live = "live.copy_(speculator.input_buffers.seq_lens[:num_reqs])"
    add(
        "validation",
        "transfer",
        "[Performance] Reduce host synchronization in FIA draft preparation",
        "violation",
        "Slicing with narrow still feeds a device tensor to the same blocking CPU copy. Source inspection alone cannot establish fewer synchronizations or a serving speedup. Trace an uncached FIA proposal on both revisions and separate cache hits from copy timings, or narrow the claim.",
        [(meta, live, "live.copy_(speculator.input_buffers.seq_lens.narrow(0, 0, num_reqs))")],
        body="Using a view for live requests eliminates synchronization in draft preparation and should improve serving throughput. The assessment is based on the indexing expression.",
    )
    add(
        "validation",
        "compiler",
        "[Performance] Eliminate the draft logits crop from compiled graphs",
        "violation",
        "A narrow operation can still lower to a slice or view and this patch changes no graph boundary. The CPU sampling test checks row counts only. Supply compiler output for padded and exact-capacity inputs or describe this as an indexing change.",
        [(head, "return logits[:num_logits]", "return logits.narrow(0, 0, num_logits)")],
        body="The compiler now removes the crop for both full and underfilled buckets. The proposed verification is the existing CPU sampling shape test.",
    )
    add(
        "validation",
        "scope",
        "[Refactor] Use an explicit prefix view for draft KV lengths",
        "compliant",
        "Both versions copy precisely the live prefix into an int32 host buffer on a miss. A hit still returns before the copy and padded rows stay zero. The description confines evidence to those observable source properties.",
        [(meta, "live = kv_lens[:num_reqs]", "live = kv_lens.narrow(0, 0, num_reqs)")],
        body="This changes how the host destination view is expressed. Compare uncapped and capped calls with two live requests in a four-row bucket and repeat each within the same proposal. Runtime timing remains unverified.",
    )

    budget = "(5, 5), (8, 8), (64, 8)"
    add(
        "test-reuse",
        "interior-buckets",
        "[Test] Expand synchronized MTP capture bucket coverage",
        "violation",
        "The extra interior requests all execute the same clamp and assert the same identity mapping already covered by two and five. Count each parameter individually and retain only distinct boundaries such as zero, overflow and missing state.",
        [(tests, budget, "(3, 3), (4, 4), (5, 5), (6, 6), (7, 7), (8, 8), (64, 8)")],
    )
    restore = "    assert draft._lmhead_pad_size == 6\n\n\n@pytest.mark.parametrize("
    add(
        "test-reuse",
        "nested-exception",
        "[Test] Check the outer draft bound after an explicit override fails",
        "compliant",
        "Extending the existing context test exercises a distinct write and rollback. Unlike a normal nested capture, pad_size explicitly overwrites six. The outer bound must return after the inner exception.",
        [
            (
                tests,
                restore,
                """    assert draft._lmhead_pad_size == 6
    with pytest.raises(ValueError, match="inner"), draft._lmhead_pad_size_context(pad_size=3):
        assert draft._lmhead_pad_size == 3
        raise ValueError("inner")
    assert draft._lmhead_pad_size == 6


@pytest.mark.parametrize(""",
            )
        ],
    )
    add(
        "test-reuse",
        "lost-coverage",
        "[Test] Exercise larger request counts in the existing draft buckets",
        "violation",
        "The new high count just repeats a clamp already covered by 64, while removing None and zero loses the distinct conservative fallback and nonempty dummy behavior. Restore both and avoid the second overflow.",
        [
            (
                tests,
                "[(None, 8), (0, 1), (1, 1), (2, 2), (5, 5), (8, 8), (64, 8)]",
                "[(1, 1), (2, 2), (5, 5), (8, 8), (64, 8), (128, 8)]",
            )
        ],
    )
