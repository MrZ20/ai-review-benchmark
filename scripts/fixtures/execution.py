"""PR fixtures for worker, runner and attention inheritance boundaries."""


def build(s):
    worker = "vllm_ascend/worker/worker.py"
    runner = "vllm_ascend/worker/v2/model_runner.py"
    compat = "vllm_ascend/_310p/worker/v2/model_runner.py"
    attention = "vllm_ascend/attention/attention_v1.py"
    profile = "vllm_ascend/device/hardware_profile.py"

    def add(rule, *args, **kwargs):
        s.add("L2-exec#" + rule, *args, **kwargs)

    sample = "def sample_tokens(self, grammar_output):"
    sample310 = "def sample_tokens(self, grammar_output: GrammarOutput | None):"
    call = "output = self.model_runner.sample_tokens(grammar_output)"
    omit = (
        worker,
        call,
        "output = self.model_runner.sample_tokens() if grammar_output is None else self.model_runner.sample_tokens(grammar_output)",
    )
    optional = (runner, sample, "def sample_tokens(self, grammar_output=None):")
    add(
        "override-contract",
        "unguided",
        "[Refactor] Use the default runner argument for unguided sampling",
        "violation",
        "NPUWorker.sample_tokens now omits the argument for ordinary decoding. NPUModelRunner310V2 still requires grammar_output and raises TypeError before sampling. Give the override the same default or keep passing None.",
        [optional, omit],
    )
    add(
        "override-contract",
        "both-samplers",
        "[Refactor] Make grammar metadata optional at runner entry",
        "compliant",
        "The default is None on both runner implementations. Existing worker calls and the 310P MTP override's explicit super calls retain the same argument and return value.",
        [optional, (compat, sample310, sample310.replace("None):", "None = None):"))],
    )
    execute = "output = self.model_runner.execute_model(scheduler_output, intermediate_tensors)"
    arg = "intermediate_tensors: IntermediateTensors | None = None,\n        dummy_run: bool = False,"
    add(
        "override-contract",
        "pp-only",
        "[Refactor] Require named intermediate tensors on the runner",
        "violation",
        "NPUWorker.execute_model always supplies a second positional argument, even on rank zero where it is None. The new keyword-only separator raises TypeError on every standard step. Preserve positional binding across the worker and both runners.",
        [(runner, arg, "*,\n        " + arg)],
    )
    add(
        "override-contract",
        "named-pp",
        "[Refactor] Label pipeline inputs at the worker boundary",
        "compliant",
        "Both runner signatures expose intermediate_tensors with the same spelling. The 310P override already delegates by keyword, so tensors received by non-first pipeline ranks reach the same parent slot.",
        [
            (
                worker,
                execute,
                execute.replace(", intermediate_tensors)", ", intermediate_tensors=intermediate_tensors)"),
            )
        ],
    )

    params = "        layer_names: list[str],\n        vllm_config: VllmConfig,\n        device: torch.device,\n    ):\n        super().__init__(kv_cache_spec, layer_names, vllm_config, device)"
    add(
        "attention-positional",
        "config-first",
        "[Refactor] Group configuration arguments in the attention builder",
        "violation",
        "AscendFlashAttentionMetadataBuilder in fa_v1.py passes layer_names second and vllm_config third positionally. Swapping those slots in its parent binds a list as the config, breaking builder initialization before the first forward. Preserve the inherited order.",
        [
            (
                attention,
                params,
                params.replace(
                    "layer_names: list[str],\n        vllm_config: VllmConfig,",
                    "vllm_config: VllmConfig,\n        layer_names: list[str],",
                ),
            )
        ],
    )
    dsa = "vllm_ascend/attention/dsa_v1.py"
    cp = "vllm_ascend/attention/context_parallel/dsa_cp.py"
    args = "attn_metadata: DSAMetadataDict | None,\n        output: torch.Tensor | None = None,\n    ) -> torch.Tensor:\n        assert output is not None"
    add(
        "attention-positional",
        "dsa-keyword",
        "[Refactor] Require explicit naming of the DSA destination",
        "violation",
        "The context-parallel wrapper in dsa_cp.py supplies output as the fifth positional argument. Making output keyword-only in the parent raises TypeError before projection on that path. Preserve the positional contract.",
        [(dsa, args, args.replace("        output:", "        *,\n        output:"))],
    )
    call_dsa = "result = super().forward(layer_name, hidden_states, kv_cache, attn_metadata, output)"
    add(
        "attention-positional",
        "dsa-named",
        "[Refactor] Identify the destination buffer in the DSA PCP call",
        "compliant",
        "The fourth argument remains metadata and the existing output keyword names the same fifth parameter on the DSA base. The PCP wrapper still passes its caller-owned buffer, including for empty local queries.",
        [(cp, call_dsa, call_dsa.replace(", output)", ", output=output)"))],
    )
    add(
        "attention-positional",
        "typed-forward",
        "[Refactor] Annotate V4.1 parallel attention output storage",
        "compliant",
        "Adding the same output annotation as the base changes neither the default nor any positional slot. The PCP forward call into dsa_v41 still binds all four operands in order.",
        [
            (
                "vllm_ascend/attention/context_parallel/dsa_v41_cp.py",
                "def forward(self, attn, positions, hidden_states, output=None):",
                "def forward(self, attn, positions, hidden_states, output: torch.Tensor | None = None):",
            )
        ],
    )

    mask = '            logits.index_fill_(-1, self.masked_token_ids, float("-inf"))'
    scope = '            with torch.profiler.record_function("ascend.mask_logits"):\n    ' + mask
    add(
        "310p-parity",
        "mask-trace",
        "[Feature] Expose masked logit updates in all Ascend sampler traces",
        "violation",
        "The new profiler range only surrounds the main runner's LM-head TP path. The separate NPUModelRunner310V2.sample calls index_fill_ directly even for the same masked-token feature. Instrument the 310P implementation too or narrow the promised scope.",
        [(runner, mask, scope)],
        body="Make the token exclusion step visible in traces of both Ascend-specific sampling implementations.",
    )
    add(
        "310p-parity",
        "both-mask-traces",
        "[Feature] Mark token exclusion in the two custom sampling paths",
        "compliant",
        "Both custom sample methods record the same range at the actual logits write. The 310P override keeps its host-history and rejection bookkeeping, and the generic upstream sampler is outside the stated scope.",
        [(runner, mask, scope), (compat, mask, scope)],
    )
    throw = 'raise NotImplementedError("fused output quantization is not yet supported for AscendAttentionBackendImpl")'
    add(
        "310p-parity",
        "shared-forward",
        "[Refactor] Identify unsupported output quantization by attention class",
        "exception",
        "AscendAttentionBackendImpl310 specializes forward_impl and inherits the public forward validation. Its diagnostic changes through inheritance, so editing the 310P file would duplicate behavior.",
        [
            (
                attention,
                throw,
                'raise NotImplementedError(f"{type(self).__name__} does not support fused output quantization.")',
            )
        ],
    )

    local = "get_current_hardware_profile().supports(HardwareCapability.LOCAL_KV_COMM_RESOURCE)"
    add(
        "hardware-profile",
        "local-comm",
        "[Refactor] Simplify worker setup for local KV transport",
        "violation",
        "The direct is_950 branch happens to agree with today's A5 profile but duplicates LOCAL_KV_COMM_RESOURCE. Adding support to another profile would skip setup on that worker. Keep the capability query.",
        [(worker, local, "is_950()")],
    )
    math = "if is_950() and torch.npu.matmul.cube_math_type is None and not torch.npu.matmul.allow_hf32:"
    add(
        "hardware-profile",
        "cube-default",
        "[Refactor] Represent the FP32 cube default in the hardware profile",
        "compliant",
        "Only the A5 profile opts into the new capability. The worker consumes that policy while respecting explicit cube_math_type and HF32 settings. No chip identity is needed at the call site.",
        [
            (
                profile,
                "    LOCAL_KV_COMM_RESOURCE = auto()",
                "    LOCAL_KV_COMM_RESOURCE = auto()\n    FP32_CUBE_DEFAULT = auto()",
            ),
            (
                profile,
                "                    HardwareCapability.LOCAL_KV_COMM_RESOURCE,",
                "                    HardwareCapability.LOCAL_KV_COMM_RESOURCE,\n                    HardwareCapability.FP32_CUBE_DEFAULT,",
            ),
            (worker, "from vllm_ascend.device.device_config import is_950\n", ""),
            (
                worker,
                math,
                math.replace(
                    "is_950()",
                    "get_current_hardware_profile().supports(HardwareCapability.FP32_CUBE_DEFAULT)",
                ),
            ),
        ],
    )
    name = "vllm_ascend._310p.worker_310p.NPUWorker310"
    default = "parallel_config.worker_cls = hardware_profile.default_worker_cls"
    add(
        "310p-containment",
        "worker-routing",
        "[Refactor] Select the compatibility worker during platform setup",
        "violation",
        "The shared platform now hardcodes the 310P implementation even though hardware_profile.default_worker_cls already supplies it. The implementation path would have to be updated in two places. Delegate to the profile and keep device behavior local.",
        [
            (
                "vllm_ascend/platform.py",
                default,
                "if hardware_profile.device_adaptor_family is DeviceAdaptorFamily.COMPATIBILITY:\n"
                f'                parallel_config.worker_cls = "{name}"\n            else:\n                '
                + default,
            )
        ],
    )
    add(
        "310p-containment",
        "local-default",
        "[Refactor] Use the 310P kernel preference as the default block size",
        "compliant",
        "Only AscendAttentionBackend310 derives its preferred size from its own [128, 64] list. Explicit sizes still bypass the hook, and standard attention needs no compatibility branch.",
        [
            (
                "vllm_ascend/_310p/attention/attention_v1.py",
                "        return 128\n\n\nclass AscendAttentionBackendImpl310",
                "        return cls.get_supported_kernel_block_sizes()[0]\n\n\nclass AscendAttentionBackendImpl310",
            )
        ],
    )
    add(
        "310p-containment",
        "bootstrap",
        "[Misc] Log compatibility worker selection before worker startup",
        "exception",
        "The process choosing the worker must log the selected class before importing the 310P module, including for import failures. This justifies the profile-based diagnostic at bootstrap. It adds no worker implementation or duplicated class path.",
        [
            (
                "vllm_ascend/platform.py",
                default,
                default
                + '\n            if hardware_profile.device_adaptor_family is DeviceAdaptorFamily.COMPATIBILITY:\n                logger.info_once("Selected 310P worker %s", parallel_config.worker_cls)',
            )
        ],
        body="Diagnose 310P worker import failures from the launcher log. The worker itself cannot report a failure that occurs before its class is loaded.",
    )
