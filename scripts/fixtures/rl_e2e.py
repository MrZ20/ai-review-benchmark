"""RL integration boundaries and regression oracles on the Qwen rollout paths."""


def build(s):
    base = "tests/e2e/common/rlhf/weight_transfer/"
    lane = "tests/e2e/pull_request/two_card/rlhf/"
    checker = lane + "state_transitions/test_weight_checker.py"
    qwen = lane + "weight_transfer/ipc/draft/test_qwen_ipc.py"
    qwen_hccl = lane + "weight_transfer/hccl/draft/test_qwen_hccl.py"
    source = base + "weight_source.py"
    cases = base + "case.py"
    adapters = base + "checkpoint_adapters.py"
    draft = base + "draft.py"
    reference = base + "reference_check.py"
    ipc = base + "npu_ipc.py"
    sparse_example = "examples/rl/rlhf_sparse_hccl.py"
    dense_example = "examples/rl/rlhf_http_hccl.py"
    worker = "vllm_ascend/worker/worker.py"
    engine = "vllm_ascend/distributed/weight_transfer/hccl_engine.py"

    def case(key, title, kind, rationale, path, before, after, *extra, body=""):
        tag = "[Test]" if path.startswith("tests/") else "[Refactor]"
        s.add(
            "L2-rl#" + rule,
            key,
            f"{tag}[RL] {title}",
            kind,
            rationale,
            [(path, before, after), *extra],
            body=body,
        )

    rule = "target-draft-isolation"
    start = "super()._start_weight_update(is_draft=is_draft)"
    case(
        "delegate",
        "Use the default weight update entry after worker preflight",
        "violation",
        "start_draft_weight_update validates draft modules but the parent defaults to the target. "
        "Draft checkpoint names then reach the wrong model. Forward is_draft on every parent start.",
        worker,
        start,
        "super()._start_weight_update()",
    )
    store = "self._last_hccl_update_info[self.model] = update_info"
    fetch = "self._last_hccl_update_info.get(self.model, update_info)"
    case(
        "cache",
        "Scope the HCCL metadata cache to the device session",
        "violation",
        "A target A, draft D, then metadata-free A round on the same worker loses A's metadata. "
        "Clearing the cache for D leaves the worker posting zero receives for A. Keep a distinct entry per model.",
        engine,
        store,
        "self._last_hccl_update_info.clear()\n            " + store,
    )
    case(
        "roles",
        "Pass the selected model explicitly to the worker preflight",
        "compliant",
        "The draft flag selects precisely one model for validation and is independently passed to the "
        "parent start. The next ordinary call defaults to target without relying on mutable role state.",
        worker,
        "model = self.get_draft_model() if is_draft else self.get_model()",
        "if is_draft:\n            model = self.get_draft_model()\n        else:\n            model = self.get_model()",
    )
    case(
        "cache-hit",
        "Name the active HCCL metadata owner once per receive",
        "compliant",
        "Both hits and misses use the selected model object as key. Alternating target and draft retains "
        "two independent records until init_transfer_engine resets the session.",
        engine,
        "if update_info.names:\n            " + store,
        "owner = self.model\n        if update_info.names:\n            self._last_hccl_update_info[owner] = update_info",
        (engine, fetch, "self._last_hccl_update_info.get(owner, update_info)"),
    )

    rule = "update-visibility"
    resume = (
        "        # A failed update may leave partially loaded weights. Keep generation\n"
        "        # paused until the workers are restarted or a full reload succeeds.\n"
        "        resume_generation(BASE_URL)\n    finally:\n        engine.shutdown()"
    )
    case(
        "cleanup",
        "Close the HCCL trainer and resume scheduling together",
        "violation",
        "If a worker fails halfway through a layer or during finish, finally now resumes all generation "
        "against potentially mixed weights. Keep resume on the success path. Shutdown alone cannot roll back.",
        dense_example,
        resume,
        "    finally:\n        engine.shutdown()\n        resume_generation(BASE_URL)",
    )
    case(
        "retry",
        "Let the trainer retry transient HCCL update failures",
        "violation",
        "The first send can fail after some ranks have loaded shards. Leaving the engine ready permits "
        "a retry on the same failed group and partial session. Fail closed, release the communicator "
        "and require a new session after recovery.",
        engine,
        '            self._state = "failed"\n            with suppress(Exception):\n'
        "                self._release_group()\n            raise",
        '            self._state = "ready"\n            raise',
    )
    case(
        "success",
        "Separate successful generation resume from HCCL teardown",
        "compliant",
        "Only successful START, transfer and FINISH return through shutdown to resume. An exception on "
        "any worker propagates through finally with the server still paused.",
        dense_example,
        resume,
        "    finally:\n        engine.shutdown()\n"
        "    # Only a completed update can make the server ready for inference.\n    resume_generation(BASE_URL)",
    )
    case(
        "failure",
        "Keep sparse rollout failures visible to the trainer",
        "compliant",
        "A sparse loader can write before it throws. Re-raising the original error still executes shutdown "
        "and skips the downstream resume, preserving the recovery boundary.",
        sparse_example,
        "        engine.send_weights(patches)\n    finally:",
        "        engine.send_weights(patches)\n    except Exception:\n"
        '        print("Sparse update failed. Recover the rollout workers before resuming.")\n        raise\n    finally:',
    )

    rule = "weight-checker"
    mismatch = (
        'assert comparison["mismatches"] == sorted(key for key in baseline if key.startswith(victim + ":"))'
    )
    case(
        "scope",
        "Reduce sensitivity to mismatch ordering across checker workers",
        "violation",
        "The partial baseline drops an entire rank. Checking only whether mismatches exist lets one "
        "reported key hide every other missing parameter. Compare the complete missing key set.",
        checker,
        mismatch,
        'assert comparison["mismatches"]',
    )
    case(
        "reset",
        "Summarize checker reset failures by number of keys",
        "violation",
        "If reset leaves one parameter untouched the comparison still reports some mismatches. "
        "Require the full baseline key set after reset before verifying checkpoint recovery.",
        checker,
        'assert set(comparison["mismatches"]) == set(baseline)',
        'assert len(comparison["mismatches"]) > 0',
    )
    case(
        "rank",
        "Check every reset checksum on TP and DP workers",
        "compliant",
        "Rank coverage alone cannot detect one parameter skipped within a rank. Exact reset key comparison "
        "adds this check while the finally block still restores the original checkpoint.",
        checker,
        'assert ranks(comparison["mismatches"]) == expected_ranks',
        'assert ranks(comparison["mismatches"]) == expected_ranks\n'
        '            assert set(comparison["mismatches"]) == set(baseline)',
    )
    case(
        "recovery",
        "Report changed checker keys when checkpoint recovery fails",
        "exception",
        "The reset and reload comparison targets the original checkpoint. Exact equality legitimately "
        "tests recovery. It makes no claim about a new training step or derived buffers.",
        checker,
        '    assert weight_checker(checker_server, "compare", baseline).json() == {\n'
        '        "match": True,\n        "mismatches": [],\n    }',
        '    restored = weight_checker(checker_server, "compare", baseline).json()\n'
        '    assert restored["match"] is True, restored["mismatches"]\n    assert restored["mismatches"] == []',
        body="Make the original checkpoint recovery test easier to diagnose on a single card.",
    )

    rule = "pause-boundary"
    pause = 'url = f"{base_url}/pause"\n    response = requests.post(url, timeout=60)'

    def mode(value):
        return (
            'url = f"{base_url}/pause"\n    response = requests.post(url, '
            f'params={{"mode": "{value}", "clear_cache": True}}, timeout=60)'
        )

    case(
        "cache",
        "Refresh the generation cache at each HCCL model cutover",
        "violation",
        "An in-flight request frozen by keep continues after the update. clear_cache cannot undo its "
        "old generated tokens. The advertised single-version boundary needs wait or abort before sending.",
        dense_example,
        pause,
        mode("keep"),
        body="The example serves concurrent clients. Each response must come from one checkpoint, including clients already decoding when training finishes.",
    )
    case(
        "drain",
        "Allow in-flight requests to finish before HCCL updates",
        "compliant",
        "wait drains in-flight generation before the trainer calls send_weights. Responses complete on "
        "the old version and new work resumes only after a successful transfer.",
        dense_example,
        pause,
        mode("wait"),
    )
    case(
        "cancel",
        "Cancel active generations before applying sparse weights",
        "compliant",
        "The HTTP pause explicitly requests abort and checks success before the sparse trainer starts. "
        "No old request survives the payload change.",
        sparse_example,
        'requests.post(f"{url}/pause", timeout=60)',
        'requests.post(f"{url}/pause", params={"mode": "abort", "clear_cache": True}, timeout=60)',
    )
    case(
        "continuation",
        "Record where an asynchronous rollout pauses for training",
        "exception",
        "This example intentionally compares an old prefix and new continuation. keep is required to "
        "resume the frozen request and no cache-clearing claim is made.",
        "examples/rl/rlhf_async_new_apis.py",
        '        await super().pause_generation(mode="keep")',
        '        await super().pause_generation(mode="keep")\n'
        '        logger.info("Keeping active requests for continuation with updated weights")',
        body="The same request spans training steps so the example can inspect its continuation.",
    )

    rule = "e2e-model-registration"
    call = "    run_draft_npu_ipc_weight_transfer(tmp_path, monkeypatch, speculative_case)"
    prompt = '("How are stars formed?", "Why are leaves green?")'
    case(
        "inline",
        "Exercise science prompts in the Qwen DFlash IPC lane",
        "violation",
        "The IPC test branches on DFlash and overrides target prompts inside the entry point. This "
        "splits case data between lanes. Put the prompt tuple on the DFlash target in case.py.",
        qwen,
        call,
        '    if speculative_case.method == "dflash":\n'
        "        target = replace(speculative_case.target, prompts=" + prompt + ")\n"
        "        speculative_case = replace(speculative_case, target=target)\n" + call,
        (qwen, "import pytest", "from dataclasses import replace\n\nimport pytest"),
    )
    case(
        "adapter",
        "Handle the draft output projection during payload assembly",
        "violation",
        "The Qwen draft fc.weight schema is now hardcoded in the shared FixedRandomWeightSource by "
        "case ID. Both draft variants already use qwen3_draft_parameters. Keep the layout there so "
        "variants and new cases inherit it automatically.",
        adapters,
        '    result.append(("fc.weight", (hidden, 3 * hidden), torch.bfloat16))\n    if eagle:',
        "    if eagle:",
        (
            source,
            '        assert parameters, f"{case.id}: reduced meta model contains no parameters"',
            '        if case.id in ("qwen3-eagle3-draft", "qwen3-dflash-draft"):\n'
            "            width = meta_config.hidden_size\n"
            '            parameters.append(("fc.weight", (width, 3 * width), torch.bfloat16))\n'
            '        assert parameters, f"{case.id}: reduced meta model contains no parameters"',
        ),
    )
    case(
        "prompts",
        "Use a science prompt set for the DFlash rollout pair",
        "compliant",
        "The DFlash target declares its prompts through WeightUpdateModelCase. Both the cold and live "
        "observations consume case.prompts via collect_draft_observation, in both supported backends.",
        cases,
        'id="qwen3-dflash",\n    target=QWEN3_DRAFT_TARGET,',
        'id="qwen3-dflash",\n    target=replace(QWEN3_DRAFT_TARGET, prompts=' + prompt + "),",
    )
    case(
        "schema",
        "Name the Qwen draft input width when expanding attention projections",
        "compliant",
        "The checkpoint adapter still doubles only EAGLE3 layer-zero Q, K and V input widths. "
        "FixedRandomWeightSource invokes it through the case hook. DFlash and the runners stay generic.",
        adapters,
        "shape = (shape[0], 2 * shape[1])",
        "output_size, input_size = shape\n            shape = (output_size, 2 * input_size)",
    )

    rule = "e2e-transaction-reuse"
    qparams = "for case in (QWEN3_EAGLE3_CASE, QWEN3_DFLASH_CASE)"
    case(
        "split",
        "List DFlash IPC updates as their own pytest entry",
        "violation",
        "EAGLE3 and DFlash use identical TP2 unpacked transactions, fixtures and marks. Duplicating "
        "the entry loses the single parameterized owner with no protocol difference. Restore DFlash "
        "to the existing parameter list.",
        qwen,
        qparams,
        "for case in (QWEN3_EAGLE3_CASE,)",
        (
            qwen,
            call,
            call + "\n\n\n@pytest.mark.e2e_model(QWEN3_DFLASH_CASE.target.model)\n"
            "def test_dflash_ipc_updates(tmp_path, monkeypatch):\n"
            "    run_draft_npu_ipc_weight_transfer(tmp_path, monkeypatch, QWEN3_DFLASH_CASE)",
        ),
    )
    case(
        "restore",
        "Shorten the speculative HCCL transaction",
        "violation",
        "run_draft_weight_transfer exercises D0→D1→D0 on both IPC and HCCL. Dropping the second step "
        "loses detection of stale state during restoration in both lanes. Retain the shared reverse update.",
        draft,
        '        ("draft", initial_source.draft_source, "initial"),\n',
        "",
    )
    case(
        "ids",
        "Use stable architecture names for the Qwen HCCL matrix",
        "compliant",
        "Both speculative cases continue to use the shared HCCL entry and draft transaction. "
        "The packed skip mark, unpacked CI run and role restoration are unchanged.",
        qwen_hccl,
        'id=f"{case.id}-aclgraph"',
        'id=f"{case.method}-{case.draft_architecture}-aclgraph"',
    )
    case(
        "barrier",
        "Name the synchronization point in the IPC draft exchange",
        "exception",
        "Unlike a separate HCCL trainer, both same-device IPC exporters must rendezvous before and "
        "after each update. The backend-specific helper stays inside the common draft protocol.",
        ipc,
        "    # Both producers export from their local NPU before generation resumes.\n    dist.barrier()",
        "    # Both producers export from their local NPU before generation resumes.\n"
        '    print(f"[trainer] IPC rank {dist.get_rank()} preparing {role} seed={source.seed}", flush=True)\n'
        "    dist.barrier()",
    )

    rule = "weight-source"
    single = 'state = {name: tensor.detach().to("cpu").contiguous() for name, tensor in self}'
    case(
        "dtype",
        "Reduce memory while writing the reference checkpoint",
        "violation",
        "The live Qwen BF16 source remains unchanged while the single-file writer casts every tensor "
        "to float16. The cold server can see rounded or overflowed values. Persist the original dtype.",
        source,
        single,
        'state = {name: tensor.detach().to("cpu", dtype=torch.float16).contiguous() for name, tensor in self}',
    )
    case(
        "seed",
        "Regenerate the local checkpoint from the model description",
        "violation",
        "A new source with its default seed discards the live draft_seed override. D0 and D1 can "
        "produce the same cold weights even though the trainer iterators differ. Write from self.",
        source,
        single,
        "checkpoint = FixedRandomWeightSource(self._case, self._device)\n"
        "            state = {name: tensor.detach().cpu().contiguous() for name, tensor in checkpoint}",
    )
    case(
        "iterator",
        "Use the trainer iterator for single-file checkpoint export",
        "compliant",
        "The writer consumes exactly the live iter_full stream, retaining the draft seed, logical shape "
        "and dtype for each name. Only device placement and contiguity change for safetensors.",
        source,
        single,
        "state = {name: tensor.detach().cpu().contiguous() for name, tensor in self.iter_full()}",
    )
    case(
        "shards",
        "Exercise the sharded reference writer for Qwen draft rollouts",
        "compliant",
        "The existing Qwen target and derived EAGLE3 and DFlash cases now use the common shard writer. "
        "Its input is iter_full(), preserving the same names and dtypes as live IPC. The final flush "
        "and index include the tail shard, while unrelated cases retain the single-file default.",
        cases,
        'id="qwen3-reduced",',
        'id="qwen3-reduced",\n    checkpoint_shard_size_bytes=512 * 2**20,',
    )

    rule = "update-reference"
    fresh = "first_draft_updated = FixedRandomWeightSource(case, device, seed=0, draft_case=draft_case, draft_seed=1)"
    distinguish = (
        "            for rank in range(tensor_parallel_size):\n                assert any(\n"
        "                    initial[rank] != updated[rank]\n                    for initial, updated in zip(\n"
        '                        references["initial"]["draft_outputs"], references["draft-1"]["draft_outputs"]\n'
        '                    )\n                ), f"Worker {rank}: D0 and D1 produce identical draft proposals"'
    )
    distinguish = (
        "            # Different parameters alone cannot expose stale weights used by a\n"
        "            # captured graph when both payloads happen to propose the same tokens.\n" + distinguish
    )
    case(
        "proposals",
        "Compare speculative rollout responses across cold and live servers",
        "violation",
        "The target verifier can accept identical final tokens even if a graph still uses D0 proposals. "
        "Removing draft_outputs from observation also removes a direct cold/live check. Keep proposal "
        "equality and the per-rank D0/D1 distinguishability check.",
        draft,
        '        "draft_outputs": draft_outputs,\n',
        "",
        (draft, distinguish, ""),
        (
            draft,
            '                (tmp_path / f"update-{update_round}-{role}-draft-outputs.json").write_text(\n'
            '                    json.dumps(observation["draft_outputs"], indent=2)\n                )\n',
            "",
        ),
    )
    case(
        "payload",
        "Share reference cache entries across rollout lanes",
        "violation",
        "Dropping payload_seed lets a cold B lookup return A under the same model, mesh and environment. "
        "That can reward skipping an update. Include the seed in every cache key.",
        reference,
        "        case.quantized_modules,\n        payload_seed,",
        "        case.quantized_modules,",
        (
            reference,
            "tuple[str, tuple[str, ...], int, float, int, int,",
            "tuple[str, tuple[str, ...], float, int, int,",
        ),
    )
    case(
        "isolated",
        "Derive the second draft payload from the initial seed",
        "compliant",
        "The target seed stays zero for both startups. D1 is distinct from D0 and both parameter "
        "digests and proposal divergence remain checked before exercising the live server.",
        draft,
        fresh,
        "first_draft_updated = FixedRandomWeightSource(\n"
        "        case, device, seed=initial_source.seed, draft_case=draft_case, draft_seed=initial_source.seed + 1\n    )",
    )
    case(
        "reference",
        "Track image and text inputs in the reference cache",
        "compliant",
        "Payload seed, environment, device and mesh remain part of the key. Including the prompts and "
        "image setting prevents a different input for the same model ID from inheriting another signature.",
        reference,
        "        case.id,\n        case.quantized_modules,",
        "        case.id,\n        case.prompts,\n        case.image_prompt,\n        case.quantized_modules,",
        (
            reference,
            "tuple[str, tuple[str, ...], int, float, int, int,",
            "tuple[str, tuple[str | tuple[int, ...], ...], bool, tuple[str, ...], int, float, int, int,",
        ),
    )

    rule = "regression-signal"
    case(
        "graphs",
        "Compare captured graph inventory after draft updates",
        "violation",
        "Matching counts allow the same number of replacement graphs with different identities. "
        "Keep the per-manager capture identities as well as capture and replay counts for D0→D1→D0.",
        reference,
        'assert current["graphs"] == previous["graphs"]',
        'assert len(current["graphs"]) == len(previous["graphs"])',
    )
    case(
        "replays",
        "Allow equal graph execution totals between snapshots",
        "violation",
        "A fully eager fallthrough leaves a role's replay count unchanged, so >= passes even when "
        "no graph executed after the update. Require a strict increase for each role and rank.",
        reference,
        "assert current_replays > previous_replays",
        "assert current_replays >= previous_replays",
    )
    case(
        "addresses",
        "Report the worker whose draft projection storage changed",
        "compliant",
        "Strict paired traversal compares every worker's projection addresses and rejects missing "
        "records. The separate proposal, digest and graph execution assertions remain in place.",
        draft,
        '                assert runtime["projection_addresses"] == original_runtime["projection_addresses"], (\n'
        '                    f"{speculative_case.id}: {role} update {update_round} changed derived tensor storage"\n'
        "                )",
        "                for rank, (old, new) in enumerate(zip(\n"
        '                    original_runtime["projection_addresses"], runtime["projection_addresses"], strict=True\n'
        '                )):\n                    assert new == old, f"Rank {rank} changed projection storage in round {update_round}"',
    )
    case(
        "diagnosis",
        "Show capture counter deltas when testing graph reuse",
        "compliant",
        "Changing only failure reporting preserves graph identity, exact capture counts and strictly "
        "increasing per-role replay counts. A recapture with matching output still fails.",
        reference,
        'assert current["captures"] == previous["captures"], f"Worker {rank}: unexpected graph recapture"',
        'assert current["captures"] == previous["captures"], (\n'
        "            f\"Worker {rank}: unexpected graph recapture {previous['captures']} -> {current['captures']}\"\n        )",
    )
