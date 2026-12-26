# SPDX-License-Identifier: Apache-2.0
from vllm.model_executor.models import deepseek_mtp

from vllm_ascend.patch.worker.patch_deepseek_mtp import _make_mtp_expert_params_mapping

# DeepSeekMTP.load_weights imports this helper into its own module.
deepseek_mtp.fused_moe_make_expert_params_mapping = _make_mtp_expert_params_mapping
