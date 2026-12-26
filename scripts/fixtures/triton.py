"""Triton review fixtures grounded in MLA, SFA, MoE and packed-cache operators."""


def build(s):
    root = "vllm_ascend/ops/triton/"
    tests = "tests/e2e/nightly/single_node/ops/singlecard_ops/triton/"
    pad = root + "pad_rows.py"
    gate = root + "flash_attention_output.py"
    slots = root + "packed_cache_slot_mapping.py"
    lse = root + "attention_update.py"
    pad_test = tests + "test_pad_rows.py"
    gate_test = tests + "test_flash_attention_gate.py"

    def add(rule, *args, **kwargs):
        s.add("L2-triton#" + rule, *args, **kwargs)

    launch = "    init_device_properties_triton()\n    numel = projected.numel()"
    narrow = "    if gate.stride(0) != gate.shape[1]:\n"
    add(
        "dispatch-contract",
        "trailing-gate",
        "[Performance] Use native sigmoid on fused projection views",
        "violation",
        "A trailing gate slice with row pitch larger than hidden selects an out-of-place expression. MLA and SFA discard the return and pass the original ungated tensor to the projection. Write to projected and preserve object identity on the fallback.",
        [(gate, launch, narrow + "        return projected * torch.sigmoid(gate)\n" + launch)],
    )
    add(
        "dispatch-contract",
        "packed-view",
        "[Refactor] Separate dense and strided gate task counts",
        "compliant",
        "A trailing slice still has unit column stride. Passing its real row pitch into the common kernel preserves the gate view, in-place destination and standalone path. Both layouts bind the warmup wrapper.",
        [
            (
                gate,
                "    if projected.stride(0) == gate.stride(0) == projected.shape[1]:",
                "    dense_rows = projected.stride(0) == gate.stride(0) == projected.shape[1]\n    if dense_rows:",
            ),
            (
                gate,
                "        tasks = projected.shape[0] * triton.cdiv(projected.shape[1], block)",
                "        rows, hidden = projected.shape\n        tasks = rows * triton.cdiv(hidden, block)",
            ),
        ],
    )
    out = "    x = torch.ops.npu._npu_format_cast(x, ACL_FORMAT_FRACTAL_ND).contiguous()"
    add(
        "dispatch-contract",
        "crop-alias",
        "[Performance] Slice away cropped rows before padding",
        "violation",
        "For a contiguous [2, 2048] matrix and pad=-1, the slice aliases x. The documented contract requires fresh storage even for cropping. Keep the single launch or explicitly copy the retained rows.",
        [(pad, out, "    if num_pad_rows < 0:\n        return x[:num_pad_rows]\n" + out)],
    )
    add(
        "dispatch-contract",
        "empty-grid",
        "[Refactor] Return the allocated empty padding destination immediately",
        "exception",
        "An exact crop to zero rows or a zero-width tensor has no legal work to launch. Returning the already allocated tensor preserves shape and dtype. This is an empty-grid boundary, with one implementation for all nonempty inputs.",
        [
            (
                pad,
                "    if output_elements:\n        _pad_rows_kernel[(triton.cdiv(output_elements, _BLOCK_ELEMENTS),)](\n            x, output, x.numel(), output_elements, _BLOCK_ELEMENTS\n        )",
                "    if not output_elements:\n        return output\n    _pad_rows_kernel[(triton.cdiv(output_elements, _BLOCK_ELEMENTS),)](\n        x, output, x.numel(), output_elements, _BLOCK_ELEMENTS\n    )",
            )
        ],
    )

    grid = "triton.cdiv(output_elements, _BLOCK_ELEMENTS)"
    add(
        "indexing",
        "round-down",
        "[Performance] Derive padding launch size from complete tiles",
        "violation",
        "A [3, 1303] FP16 input padded to seven rows needs 9121 writes. Floor division launches two 4096-element tiles, leaving 929 elements uninitialized. Round up the grid and retain the masked last store.",
        [(pad, grid, "max(1, output_elements // _BLOCK_ELEMENTS)")],
    )
    add(
        "indexing",
        "aligned-cut",
        "[Refactor] Compute the padding tile count with integer arithmetic",
        "compliant",
        "For every nonempty output the integer formula includes the last partial tile and adds no tile at exact multiples. The existing distinct input and output masks also preserve crop and zero-fill semantics.",
        [(pad, grid, "(output_elements + _BLOCK_ELEMENTS - 1) // _BLOCK_ELEMENTS")],
    )
    add(
        "indexing",
        "stride-units",
        "[Refactor] Pass slot map row pitch from the tensor descriptor",
        "violation",
        "Triton pointer offsets count elements. An int64 slot view with stride two now passes sixteen, so token one reads element sixteen and later tokens can go out of bounds. Use the original element stride, including for deferred single jobs.",
        [(slots, "            slots.stride(0),", "            slots.stride(0) * slots.element_size(),")],
    )
    add(
        "indexing",
        "wide-offset",
        "[BugFix] Widen padding tile offsets before multiplication",
        "compliant",
        "The program ID is widened before multiplying by 4096. Pointer addition stays in element units on matrices above the int32 range, while input validity and output tail masks remain independent.",
        [(pad, "tl.program_id(0) * BLOCK", "tl.program_id(0).to(tl.int64) * BLOCK")],
    )

    valid = "valid = mask & (tokens < valid_end) & (slots >= 0)"
    add(
        "write-ownership",
        "swa-tail",
        "[Performance] Simplify uncompressed slot address generation",
        "violation",
        "For ratio one, a smaller replay can leave a positive slot in a padded row. Dropping valid_end publishes a live address instead of -1, allowing SWA cache writes to overwrite another request. Keep both logical length bounds on every plane.",
        [
            (
                slots,
                valid,
                "valid = mask & (slots >= 0)\n    if COMPRESS_RATIO == 2:\n        valid &= tokens < valid_end",
            )
        ],
    )
    add(
        "write-ownership",
        "group-writer",
        "[Refactor] Rebase grouped output addresses on the first mapping",
        "violation",
        "With two eligible groups, both programs load flat_slots from the first pointer triple while reading distinct slot arrays. They race on group zero and leave group one stale. Resolve the output from each program's own group.",
        [(slots, "flat_slots = tl.load(group + 2)", "flat_slots = tl.load(pointers_ptr + 2)")],
    )
    add(
        "write-ownership",
        "mask-split",
        "[Refactor] Separate active slot bounds from compression policy",
        "compliant",
        "Both batched and standalone launches share the helper. Limiting the active range by request_end, num_actual_tokens and the carrier mask still writes -1 over stale padded destinations, including uncompressed slots.",
        [(slots, valid, "in_batch = mask & (tokens < valid_end)\n    valid = in_batch & (slots >= 0)")],
    )
    add(
        "write-ownership",
        "adjacent-slices",
        "[Refactor] Spell out the packed slot overlap test",
        "exception",
        "Half-open intervals let neighboring contiguous output views share an allocation without sharing a written byte. Equal endpoints are safe. Any positive overlap still takes ordered individual launches.",
        [
            (
                slots,
                "            if current[0] < previous[1]:\n                return True",
                "            previous_end = previous[1]\n            current_start = current[0]\n            if previous_end > current_start:\n                return True",
            )
        ],
    )

    sigmoid = "scale = tl.sigmoid(gates).to(gate.dtype.element_ty)"
    add(
        "numerics",
        "gate-rounding",
        "[Performance] Keep gate sigmoid in FP32 through the multiply",
        "violation",
        "BF16 SFA gating must match projected * torch.sigmoid(gate), which rounds the sigmoid before multiplying. Removing that cast changes output bits for the non-unit projection in test_all_bf16_gate_patterns_preserve_intermediate_rounding. Restore the intermediate rounding.",
        [
            (
                gate,
                "        # Preserve the intermediate rounding of torch.sigmoid(gate).\n        " + sigmoid,
                "        scale = tl.sigmoid(gates)",
            )
        ],
    )
    add(
        "numerics",
        "lse-cancellation",
        "[Refactor] Convert previous chunk scores to absolute LSE before centering",
        "violation",
        "On a second merge with previous=anchor=2**24 and relative score 0.5, the proposed FP32 addition rounds to 2**24 and subtraction returns zero. Compute the anchor difference first to preserve small relative masses.",
        [(lse, "score = score + (previous - anchor)", "score = (score + previous) - anchor")],
    )
    add(
        "numerics",
        "separate-offset",
        "[Refactor] Name the normalization shift for prior attention chunks",
        "compliant",
        "The subtraction still happens before adding the small relative score. Equal large anchors yield a zero shift, retaining the previous mass even when it is below one FP32 ULP of the anchor.",
        [
            (
                lse,
                "score = score + (previous - anchor)",
                "anchor_shift = previous - anchor\n            score = score + anchor_shift",
            )
        ],
    )
    add(
        "numerics",
        "gate-oracle",
        "[Test] Compare replayed output gates with an eager in-place reference",
        "compliant",
        "The oracle clones the input and multiplies by a separately materialized PyTorch sigmoid at BF16 precision. It remains independent of the Triton kernel under test and checks the actual replay output exactly.",
        [
            (
                gate_test,
                "        expected = a * torch.sigmoid(gate)\n        graph.replay()",
                "        expected = a.clone().mul_(torch.sigmoid(gate))\n        graph.replay()",
            )
        ],
    )

    bounds = "boundaries = (hidden, SMALL_GATE_ELEMENTS + 1, MEDIUM_GATE_ELEMENTS, LARGE_GATE_ELEMENTS)"
    add(
        "specialization",
        "prefill-tier",
        "[Performance] Reduce the output gate warmup set for short requests",
        "violation",
        "For hidden 1536, 683 tokens reach 1,049,088 elements and BLOCK 8192. Removing the large boundary leaves no key for this supported prefill. Cover that block with a representative row count and check compiler entry after registry warmup.",
        [(gate, bounds, "boundaries = (hidden, SMALL_GATE_ELEMENTS + 1, MEDIUM_GATE_ELEMENTS)")],
    )
    add(
        "specialization",
        "row-constexpr",
        "[Performance] Expose attention update lengths to the compiler",
        "violation",
        "Rows vary across prefill steps. Replacing do_not_specialize with a constexpr creates a separate signature for every length, even 129 and 130 with the same grid and input count. Keep ROWS dynamic and measure compilation counts.",
        [
            (
                lse,
                '# Batch size varies across prefill steps; reuse the compiled kernel.\n@triton.jit(do_not_specialize=["ROWS"])',
                "@triton.jit",
            ),
            (lse, "    ROWS,\n    COUNT:", "    ROWS: tl.constexpr,\n    COUNT:"),
        ],
    )
    add(
        "specialization",
        "boundary-rows",
        "[Refactor] Compute warmup rows explicitly for the output gate",
        "compliant",
        "Rounding each threshold to its first whole row and passing it through the same block selector covers reachable constexpr tiers. Duplicate blocks collapse into the set. Runtime token counts remain unspecialized.",
        [
            (
                gate,
                "        blocks = sorted({_flash_attention_gate_block_size(triton.cdiv(n, hidden) * hidden) for n in boundaries})",
                "        rows = (triton.cdiv(n, hidden) for n in boundaries)\n        blocks = sorted({_flash_attention_gate_block_size(count * hidden) for count in rows})",
            )
        ],
    )
    add(
        "specialization",
        "grid-cap",
        "[Refactor] Compute the gate launch width at the call site",
        "exception",
        "The number of programs varies with the token count and core cap, but the same registered wrapper still receives the same block, strides, pointer classes and dynamic numel. A grid change alone does not require more variants.",
        [
            (
                gate,
                "    grid = (min(tasks, get_vectorcore_num()),)\n    _FLASH_ATTENTION_GATE_KERNEL(",
                "    _FLASH_ATTENTION_GATE_KERNEL(",
            ),
            (
                gate,
                "        grid=grid,\n    )\n    return projected",
                "        grid=(min(tasks, get_vectorcore_num()),),\n    )\n    return projected",
            ),
        ],
    )

    small = "if numel <= SMALL_GATE_ELEMENTS:\n        return 512"
    add(
        "performance-evidence",
        "single-token",
        "[Performance] Speed up low-batch output gating with larger tiles",
        "violation",
        "At one token and hidden 1536 a 2048-element tile supplies just one program versus three before. Grid size alone proves no slowdown. The speedup claim needs matched device, shape, baseline and synchronized timings for decode and prefill.",
        [(gate, small, small.replace("512", "2048"))],
        body="Larger tiles reduce the number of programs for one-token requests. We expect this to improve end-to-end decode throughput based on launch counts.",
    )
    add(
        "performance-evidence",
        "launch-audit",
        "[Test] Cover one-token gate launches in the accuracy matrix",
        "compliant",
        "The new input checks projection identity, independent sigmoid output and padding for one-token shapes. The PR makes no latency inference from the smaller grid. Device performance remains unmeasured.",
        [(gate_test, "((1024, 1536), (17, 129))", "((1, 1536), (1024, 1536), (17, 129))")],
        body="Exercise the short decode layout in the existing correctness test. No throughput or timing claim is made.",
    )

    shape = "        (3, 1303, 7, torch.float16, True),"
    add(
        "delivery-evidence",
        "tile-file",
        "[Test] Exercise pad_rows across a tile boundary",
        "violation",
        "The nightly suite already owns test_pad_rows.py with a bit-pattern and replay matrix. A second file for one tail shape fragments operator coverage. Add the shape to that table and keep the exact copy and zero-fill checks.",
        [
            (
                tests + "test_pad_rows_tail.py",
                None,
                """# SPDX-License-Identifier: Apache-2.0
import pytest
import torch
from vllm.triton_utils import HAS_TRITON

from vllm_ascend.ops.triton.pad_rows import pad_rows


@pytest.mark.skipif(not HAS_TRITON, reason="requires Triton")
def test_tile_boundary():
    x = torch.arange(4097, device="npu").reshape(1, 4097)
    assert torch.equal(pad_rows(x, 1), torch.nn.functional.pad(x, (0, 0, 0, 1)))
""",
            )
        ],
    )
    add(
        "delivery-evidence",
        "tile-table",
        "[Test] Cover a one-element pad_rows input tail at replay",
        "compliant",
        "The existing table now places a single live element in the second tile. Random bit patterns, graph replay with changed values, independent reference, output storage and zero padding are all checked in the operator's existing file.",
        [(pad_test, shape, shape + "\n        (1, 4097, 2, torch.bfloat16, True),")],
    )
    add(
        "delivery-evidence",
        "smoke-only",
        "[Test] Check output gate launch compatibility across NPU dtypes",
        "violation",
        "The strided-layout test now verifies shape and object identity only. A no-op can pass even if the gate is never applied, including FP32 tail views. Restore comparison against the materialized sigmoid for each dtype.",
        [
            (
                gate_test,
                "    expected = projected * torch.sigmoid(gate)\n    assert flash_attention_gate(projected, gate) is projected\n"
                '    tolerance = {"atol": 0, "rtol": 0} if dtype == torch.bfloat16 else {}\n    torch.testing.assert_close(projected, expected, **tolerance)',
                "    assert flash_attention_gate(projected, gate) is projected\n    assert projected.shape == gate.shape",
            )
        ],
    )
