"""Worker and platform patch lifecycle cases based on the pinned catalog."""


def build(s):
    root = "vllm_ascend/patch/"
    catalog = root + "__init__.py"
    workers = root + "worker/__init__.py"
    platform = root + "platform/__init__.py"
    adapter = root + "worker/patch_deepseek_mtp.py"
    profiler = root + "worker/patch_worker_profiler.py"
    dummy = root + "worker/patch_dummy_weight.py"
    balance = root + "platform/patch_balance_schedule.py"
    core = root + "platform/patch_engine_core.py"
    utils = root + "platform/patch_torch_utils.py"

    def case(key, title, kind, why, *edits, body=""):
        s.add("L2-patch#" + rule, key, "[Refactor][Patch] " + title, kind, why, list(edits), body=body)

    def move_mtp(name, phase="worker", *, import_module=True):
        old = "import vllm_ascend.patch.worker.patch_deepseek_mtp  # noqa\n"
        new = f"import vllm_ascend.patch.{phase}.{name}  # noqa\n"
        changes = [
            (adapter, s.read(adapter), None),
            (root + phase + "/" + name + ".py", None, s.read(adapter)),
            (catalog, "worker/patch_deepseek_mtp.py", f"{phase}/{name}.py"),
            (workers, old, new if import_module and phase == "worker" else ""),
        ]
        if import_module and phase == "platform":
            neighbor = "import vllm_ascend.patch.platform.patch_distributed  # noqa\n"
            changes.append((platform, neighbor, new + neighbor))
        return changes

    rule = "registered"
    case(
        "import",
        "Group the draft mapping adapter with the expert patches",
        "violation",
        "The file and catalog move together, but the worker package drops the old import without "
        "importing the renamed module. DeepSeekMTP now uses the original mapping and can miss replicas. "
        "Import the replacement in worker/__init__.py.",
        *move_mtp("patch_mtp_expert_mapping", import_module=False),
    )
    case(
        "phase",
        "Install the MTP replica mapping during platform registration",
        "violation",
        "The MTP helper belongs to per-worker model loading. This move imports model code during "
        "global platform setup and removes the direct worker registration while the catalog still "
        "places it under Worker Patch. Register it in the worker package only.",
        *move_mtp("patch_mtp_replicas", "platform"),
    )
    case(
        "worker",
        "Name the DeepSeek MTP patch after the replica mapping it adapts",
        "compliant",
        "The model helper is still imported exactly once in the worker package before model "
        "construction. Its renamed catalog entry stays under Worker Patch with the original issue.",
        *move_mtp("patch_deepseek_mtp_mapping"),
    )
    platform_import = "import vllm_ascend.patch.platform.patch_torch_utils  # noqa"
    case(
        "platform",
        "Name the platform tensor-view backport after host storage",
        "compliant",
        "The platform package imports the renamed module before model code can capture the UVA helper. "
        "The platform catalog and the existing unit-test import are updated together. This is the "
        "same v0.35.0 override, with no new target.",
        (utils, s.read(utils), None),
        (root + "platform/patch_host_tensor_view.py", None, s.read(utils)),
        (platform, platform_import, platform_import.replace("patch_torch_utils", "patch_host_tensor_view")),
        (catalog, "platform/patch_torch_utils.py", "platform/patch_host_tensor_view.py"),
        (
            "tests/ut/patch/platform/test_patch_torch_utils.py",
            "import patch_torch_utils",
            "import patch_host_tensor_view",
        ),
    )

    rule = "catalog-entry"
    reason = (
        "#       The upstream profiler support table has no NPU entry, so enabled\n"
        "#       profiling prevents NPUWorker from using the parent constructor."
    )
    how = "#   How: Supply the draft's count when its loader omits the argument."
    select = (
        '    if "num_redundant_experts" not in bound.arguments:\n'
        '        bound.arguments["num_redundant_experts"] = model.num_redundant_experts'
    )
    select_alt = (
        '    if "num_redundant_experts" in bound.arguments:\n'
        "        return fused_moe_make_expert_params_mapping(model, *args, **kwargs)\n"
        '    bound.arguments["num_redundant_experts"] = model.num_redundant_experts'
    )
    case(
        "why",
        "Shorten the worker profiling notes in the patch inventory",
        "violation",
        "The profiler entry retains the target, implementation and #65565 removal plan but leaves Why "
        "empty. Document why the upstream support table blocks construction on NPU.",
        (catalog, reason + "\n", ""),
    )
    case(
        "mapping",
        "Pass explicit MTP replica counts through without rewriting arguments",
        "violation",
        "The worker implementation now has an explicit pass-through branch but the PR does not update "
        "the catalog. Record how it preserves explicit values, including zero, alongside the omission path.",
        (adapter, select, select_alt),
    )
    case(
        "binding",
        "Clarify how the MTP adapter handles an explicit replica count",
        "compliant",
        "The worker's explicit-argument path and the catalog change together. The target, reason, "
        "upstream PR and removal plan remain attached to the same binding.",
        (adapter, select, select_alt),
        (
            catalog,
            how,
            "#   How: Forward explicit counts unchanged, including zero. Supply the model's\n"
            "#        redundant expert count only if the caller omitted it.",
        ),
    )
    case(
        "validator",
        "Document both bindings of the worker profiler validator",
        "compliant",
        "Both patched symbols, the upstream limitation, cached-import behavior, related PR and removal "
        "trigger are present. The revised entry also identifies when the validation runs.",
        (
            catalog,
            reason,
            "#       NPUWorker calls the GPUWorker constructor before it can configure a local profiler.\n"
            "#       The parent validator has no NPU entry and rejects enabled torch profiling.",
        ),
    )

    rule = "upstream-plan"
    metrics_plan = (
        "#    Related PR (if no, explain why):\n"
        "#       No upstream PR. The command is Ascend MS metric control.\n"
        "#    Future Plan:\n"
        "#       Drop the monkeypatch if upstream grows a generic runtime-config RPC."
    )
    case(
        "metrics",
        "Condense the runtime metrics control inventory",
        "violation",
        "The metrics override now has neither an upstream proposal nor a retirement condition. "
        "State when the generic engine/worker RPC will replace these bindings.",
        (catalog, metrics_plan, "#       The command is local to Ascend MS metrics."),
    )
    case(
        "view",
        "Record the release boundary for the host tensor view backport",
        "compliant",
        "Even without a linked upstream PR the plan has an observable removal trigger. The live "
        "v0.35.0 gate identifies exactly which supported release still needs the backport.",
        (
            catalog,
            "#       Remove this patch after the NPU branch is available upstream.",
            "#       Remove this adapter when v0.35.0 leaves the support matrix or its\n"
            "#       torch_utils helper delegates NPU host views to the platform.",
        ),
    )
    case(
        "future",
        "Refine the metric-level RPC migration criteria",
        "exception",
        "A local-only feature need not invent a related upstream PR. The entry names the missing "
        "generic hook and a testable condition under which both overrides can be deleted.",
        (
            catalog,
            metrics_plan,
            "#    Related PR (if no, explain why):\n"
            "#       No upstream proposal covers cross-stage Ascend metric updates.\n"
            "#    Future Plan:\n#       Remove both overrides once the native runtime-config API can send\n"
            "#       a metric level to every EngineCore and worker across pipeline stages.",
        ),
    )

    rule = "minimal-target"
    mtp_binding = "deepseek_mtp.fused_moe_make_expert_params_mapping = _make_mtp_expert_params_mapping"
    global_import = (
        "from vllm.model_executor.models import deepseek_mtp",
        "from vllm.model_executor.layers import fused_moe\nfrom vllm.model_executor.models import deepseek_mtp",
    )
    targets = "#   Target: vllm.model_executor.models.deepseek_mtp.fused_moe_make_expert_params_mapping"
    case(
        "global",
        "Cover direct callers of the fused expert mapping utility",
        "violation",
        "DeepSeekMTP reads its own imported binding. Replacing the shared fused_moe export extends "
        "the draft-specific default to unrelated consumers without a reason in Why. Restrict the "
        "override to deepseek_mtp's local name.",
        (adapter, *global_import),
        (
            adapter,
            mtp_binding,
            mtp_binding + "\n"
            "fused_moe.fused_moe_make_expert_params_mapping = _make_mtp_expert_params_mapping",
        ),
        (
            catalog,
            targets,
            targets
            + "\n#           vllm.model_executor.layers.fused_moe.fused_moe_make_expert_params_mapping",
        ),
    )
    case(
        "local",
        "Keep MTP mapping argument normalization at the model import",
        "compliant",
        "Signature binding still invokes the imported original. Only the DeepSeek MTP module's copy "
        "is rebound. Other fused MoE consumers see no change.",
        (
            adapter,
            "_mapping_signature = signature(fused_moe_make_expert_params_mapping)",
            "_mapping_signature = signature(deepseek_mtp.fused_moe_make_expert_params_mapping)",
        ),
        (
            catalog,
            how,
            "#   How: Bind calls against DeepSeekMTP's imported helper signature, supply an\n"
            "#        omitted replica count and replace only this module's local reference.",
        ),
    )
    case(
        "aliases",
        "Explain the profiler override across cached worker imports",
        "exception",
        "The two validator assignments are intentional. GPUWorker captured its own imported function "
        "and later importers resolve the defining module. The catalog explicitly justifies both.",
        (
            catalog,
            reason,
            reason + "\n#       GPUWorker caches its validator at import, while later imports read\n"
            "#       profiler.wrapper directly. Both names must resolve to the same check.",
        ),
        (
            profiler,
            "profiler_wrapper.validate_worker_profiler_config = validate_worker_profiler_config\n"
            "gpu_worker.validate_worker_profiler_config = validate_worker_profiler_config",
            "gpu_worker.validate_worker_profiler_config = validate_worker_profiler_config\n"
            "profiler_wrapper.validate_worker_profiler_config = validate_worker_profiler_config",
        ),
    )

    rule = "deprecated-channel"
    old_config = (
        "#       Set --additional-config '{\"enable_balance_scheduling\": true}' or\n"
        "#       set environmental variable VLLM_ASCEND_BALANCE_SCHEDULING=1 (deprecated)."
    )
    new_config = (
        '#       Set --additional-config \'{"scheduler_config":{"enable_balance_scheduling":true}}\'.\n'
        "#       The deprecated VLLM_ASCEND_BALANCE_SCHEDULING variable is no longer read."
    )
    active = "        return bool(get_ascend_config().scheduler_config.enable_balance_scheduling)"
    case(
        "env",
        "Honor legacy balance settings during engine initialization",
        "violation",
        "The new environment check runs before the typed scheduler setting and overrides explicit "
        "false. Keep scheduler_config.enable_balance_scheduling authoritative and the retired variable "
        "out of the activation path.",
        (balance, "import time\n", "import os\nimport time\n"),
        (
            balance,
            "def _balance_scheduling_enabled(vllm_config) -> bool:\n",
            "def _balance_scheduling_enabled(vllm_config) -> bool:\n"
            '    if os.environ.get("VLLM_ASCEND_BALANCE_SCHEDULING") == "1":\n        return True\n',
        ),
        (
            catalog,
            old_config,
            "#       VLLM_ASCEND_BALANCE_SCHEDULING=1 takes precedence over the scheduler configuration.",
        ),
    )
    case(
        "operator",
        "Refresh the balance scheduler activation instructions",
        "violation",
        "The catalog now presents the retired environment variable as the primary supported switch. "
        "The actual platform predicate reads scheduler_config. Point operators to additional_config "
        "and identify the old variable as deprecated.",
        (
            catalog,
            old_config,
            "#       Enable with VLLM_ASCEND_BALANCE_SCHEDULING=1 before the engine starts.",
        ),
    )
    case(
        "nested",
        "Show the nested balance scheduler option in the patch catalog",
        "compliant",
        "The documented nested additional_config value matches the normal AscendConfig consumer. "
        "The historical environment spelling is explicitly retired, not an alternative source of truth.",
        (catalog, old_config, new_config),
    )
    case(
        "startup",
        "Clarify scheduler selection during the engine startup window",
        "compliant",
        "The initialized typed scheduler value retains priority. The existing startup path still checks "
        "the nested config before the old top-level key and never reads an environment switch.",
        (
            balance,
            active,
            "        scheduler = get_ascend_config().scheduler_config\n"
            "        return bool(scheduler.enable_balance_scheduling)",
        ),
        (
            catalog,
            old_config,
            new_config
            + "\n#       Before initialization the nested scheduler key also wins over the legacy top-level key.",
        ),
    )

    rule = "behavior-audit"
    dp = "    elif _balance_scheduling_enabled(vllm_config):"
    dp_how = "#      is performed by patch_engine_core.py when balance scheduling is enabled)"
    case(
        "default",
        "Consolidate DP core selection for standard scheduling",
        "violation",
        "The else now replaces DPEngineCoreProc for every deployment without DyntraLB, including "
        "balance-disabled configurations. No deployment-wide justification is supplied. Retain the "
        "balance predicate before selecting this engine class.",
        (core, dp, "    else:"),
        (
            core,
            "import BalanceDPEngineCoreProc, _balance_scheduling_enabled",
            "import BalanceDPEngineCoreProc",
        ),
        (catalog, dp_how, "#      is performed by patch_engine_core.py when DyntraLB is disabled)"),
    )
    case(
        "dispatch",
        "Make the DP engine selection branches independent",
        "compliant",
        "Early return preserves DyntraLB priority and only the explicit balance flag selects its "
        "alternative core. Default deployments keep the upstream class.",
        (core, dp, "        return\n    if _balance_scheduling_enabled(vllm_config):"),
        (
            catalog,
            dp_how,
            "#      is performed only for enabled balance scheduling after DyntraLB is ruled out)",
        ),
    )
    case(
        "seed",
        "Make dummy FP8 simulation use per-parameter random streams",
        "violation",
        "Changing the generator seed for every NPU FP8 dummy parameter alters reproducibility across "
        "all users of the loader. This PR supplies neither an opt-in nor a rationale for the new "
        "global semantics. Preserve the supplied seed or justify the change.",
        (
            dummy,
            "torch.Generator(device=param.device).manual_seed(seed)",
            "torch.Generator(device=param.device).manual_seed(seed + sum(name.encode()))",
        ),
        (
            catalog,
            "#       random codes on NPU. Delegate E8M0, packed INT8/UINT8/FP4, other",
            "#       random codes on NPU with a name-based seed. Delegate E8M0, packed INT8/UINT8/FP4, other",
        ),
    )
    case(
        "zero",
        "Preserve the requested collective root for 310P broadcast",
        "exception",
        "The hardware-specific adapter is unconditional on eligible devices, but its purpose is explicit. "
        "For group_src the all-gather result uses group indices. The PR explains why honoring that "
        "argument is required for every caller, including users with no optional feature enabled.",
        (
            root + "platform/patch_distributed.py",
            "tensor[...] = tensor_list[src]",
            "tensor[...] = tensor_list[root]",
        ),
        (
            catalog,
            "#       rewrite all_reduce and broadcast in torch.distributed",
            "#       Rewrite all_reduce and broadcast in torch.distributed. Select the gathered\n"
            "#       broadcast row by group_src when callers pass a group-relative root.",
        ),
        body="All 310P NPU callers of the broadcast adapter must receive the requested group source. "
        "For group_src=1, selecting the default src=0 copies the wrong rank. This restores the collective API contract for every caller, so a feature switch would leave some participants using different roots.",
    )

    rule = "sunset-issue"
    issue = "#       Track removal in https://github.com/vllm-project/vllm-ascend/issues/28170"
    mtp_plan = (
        "#   Future plan: Remove once all supported vLLM versions load local MTP replicas without this patch."
    )

    # Splitting the installer preserves the specific MTP override tracked by #28170.
    def split_installer(name, plan):
        new = root + f"worker/{name}.py"
        old = "# DeepSeekMTP.load_weights imports this helper into its own module.\n" + mtp_binding + "\n"
        return [
            (adapter, old, ""),
            (adapter, "from vllm.model_executor.models import deepseek_mtp\n", ""),
            (
                new,
                None,
                "# SPDX-License-Identifier: Apache-2.0\n"
                "from vllm.model_executor.models import deepseek_mtp\n\n"
                "from vllm_ascend.patch.worker.patch_deepseek_mtp import _make_mtp_expert_params_mapping\n\n"
                + old,
            ),
            (
                workers,
                "import vllm_ascend.patch.worker.patch_deepseek_mtp  # noqa",
                f"import vllm_ascend.patch.worker.{name}  # noqa",
            ),
            (catalog, "worker/patch_deepseek_mtp.py", "worker/" + name + ".py"),
            (catalog, mtp_plan + "\n" + issue, plan),
        ]

    case(
        "tracker",
        "Separate the DeepSeek draft installer from mapping argument handling",
        "violation",
        "The installer now owns the override, but its Future Plan links only the umbrella tracker "
        "#26187. Preserve the dedicated removal issue #28170, which explicitly links back to that tracker.",
        *split_installer("patch_mtp_install", mtp_plan + "\n" + issue.replace("28170", "26187")),
    )
    block_patch = root + "worker/patch_block_table.py"
    case(
        "upstream",
        "Align block table constructors for late worker imports",
        "violation",
        "The existing worker file gains another monkey patch on the defining module. Its textual "
        "int64 migration plan lacks a dedicated sunset issue for that new binding. Track it in "
        "Future Plan with a backlink from the issue to #26187.",
        (
            block_patch,
            "from vllm.v1.worker.gpu import model_runner",
            "from vllm.v1.worker.gpu import block_table, model_runner",
        ),
        (
            block_patch,
            "model_runner.BlockTables = block_tables_cls",
            "model_runner.BlockTables = block_tables_cls\nblock_table.BlockTables = block_tables_cls",
        ),
        (
            catalog,
            "#   1. `vllm.v1.worker.gpu.block_table.BlockTables`",
            "#   1. `vllm.v1.worker.gpu.block_table.BlockTables` and `vllm.v1.worker.gpu.model_runner.BlockTables`",
        ),
        (
            catalog,
            "#       but vllm default is torch.int64 dtype.",
            "#       but vllm default is torch.int64 dtype. Late imports read the defining module,\n"
            "#       while the worker runner has already captured its own class reference.",
        ),
    )
    case(
        "dedicated",
        "Split the draft expert mapping installer from its argument adapter",
        "compliant",
        "The new installer owns the same MTP binding tracked in #28170. The Future Plan retains "
        "that dedicated URL and the issue itself refers back to #26187. The upstream PR is separate.",
        *split_installer("patch_mtp_loader", mtp_plan + "\n" + issue + " (parent tracker #26187)."),
    )
    case(
        "existing",
        "Identify which MTP expert count comes from the checkpoint loader",
        "exception",
        "A local variable rename inside the existing wrapper adds no override. Its linked #28170 "
        "still tracks the same upstream binding. No additional sunset issue is required.",
        (
            adapter,
            select,
            '    replica_arg = "num_redundant_experts"\n'
            "    if replica_arg not in bound.arguments:\n        bound.arguments[replica_arg] = model.num_redundant_experts",
        ),
        (
            catalog,
            how,
            "#   How: Keep any loader-supplied num_redundant_experts value and fill only omissions.",
        ),
    )
