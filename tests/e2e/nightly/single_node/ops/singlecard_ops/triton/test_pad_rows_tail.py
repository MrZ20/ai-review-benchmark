# SPDX-License-Identifier: Apache-2.0
import pytest
import torch
from vllm.triton_utils import HAS_TRITON

from vllm_ascend.ops.triton.pad_rows import pad_rows


@pytest.mark.skipif(not HAS_TRITON, reason="requires Triton")
def test_tile_boundary():
    x = torch.arange(4097, device="npu").reshape(1, 4097)
    assert torch.equal(pad_rows(x, 1), torch.nn.functional.pad(x, (0, 0, 0, 1)))
