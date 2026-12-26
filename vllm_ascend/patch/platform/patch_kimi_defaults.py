from vllm.model_executor.models.config import MODELS_CONFIG_MAP, VerifyAndUpdateConfig

# Keep native MXFP4 weights on Ascend's compressed-tensors path and
# leave attention and cache defaults to the NPU platform.
for architecture in ("KimiK3ForConditionalGeneration", "KimiK3MTPModel", "KimiK31ForConditionalGeneration"):
    MODELS_CONFIG_MAP[architecture] = VerifyAndUpdateConfig

for architecture in tuple(MODELS_CONFIG_MAP):
    MODELS_CONFIG_MAP[architecture] = VerifyAndUpdateConfig
