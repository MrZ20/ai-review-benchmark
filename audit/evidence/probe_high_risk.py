"""CPU-only evidence probes for historical benchmark adjudication.

Loads exact historical function bodies with git show. NPU dependencies are
replaced with narrow stubs; this proves Python branch/collective order only,
not the failure frequency or performance of physical Ascend devices.
"""
from __future__ import annotations

import ast
import contextlib
import json
import logging
import subprocess
import sys
import threading
from pathlib import Path
from types import MethodType, ModuleType, SimpleNamespace as NS
from typing import NamedTuple

REPO = Path(__file__).resolve().parents[3] / 'vllm-ascend'
SHAS = {
    'mega_r1': '0a91e40c6a489368f14fa55d0e2a6ea73aa969be',
    'mega_r2': '830c1f0eb3fbbd63925a14fea916dbb02d1da690',
    'reload_r1': '3299fd5f5639b02586d459f1d694042c6fc97799',
    'reload_r2': '2ae3f717337a7732e002c8663a9afacd9cff44a0',
    'fa3_r1': '9671d8835185d95731d33b035fc5b07179af7565',
    'fa3_r2': 'f7f0492a7e8768d8d93e916165eea0fe97728857',
}


def extract(sha, path, name, env):
    source = subprocess.check_output(['git', '-C', str(REPO), 'show', f'{sha}:{path}'], text=True)
    node = next(n for n in ast.walk(ast.parse(source)) if isinstance(n, ast.FunctionDef) and n.name == name)
    node.decorator_list = []
    module = ast.Module(body=[ast.ImportFrom(module='__future__', names=[ast.alias(name='annotations')], level=0), node], type_ignores=[])
    exec(compile(ast.fix_missing_locations(module), f'{sha}:{path}', 'exec'), env)
    return env[name]


class Shape(NamedTuple):
    quant: str
    num_experts: int
    def fits_target(self, target):
        return self.num_experts < target.num_experts


class Buffer:
    def __init__(self, factory, owner, params):
        self.owner = owner
    def fits(self, params):
        return True
    def view(self, params):
        return NS(group=self.owner.group)


def probe_mega(sha, fault):
    barrier = threading.Barrier(2, timeout=1)
    values = {}
    calls = [0, 0]
    outcomes = [None, None]
    def agree(scope, value):
        ordinal = calls[scope.rank]
        calls[scope.rank] += 1
        values[(ordinal, scope.rank)] = value
        barrier.wait()
        peers = [values[(ordinal, rank)] for rank in range(2)]
        barrier.wait()
        return peers
    stub_name = 'vllm_ascend.ops.fused_moe.moe_utils'
    stub = ModuleType(stub_name)
    stub._get_cann_mega_moe_quant_settings = lambda quant: (0, None, None)
    sys.modules[stub_name] = stub
    func = extract(sha, 'vllm_ascend/ops/fused_moe/mega_moe_context.py', 'try_share_mega_moe_buffer', {
        '_agree': agree, 'MainOwnedMegaMoEBuffer': Buffer, 'logger': logging.getLogger('probe')
    })
    group = object()
    def worker(rank):
        scope = NS(rank=rank, device_group=group)
        def factory(group, **params):
            if fault and rank == 0:
                raise RuntimeError('injected rank-local factory exception')
            return NS(group=group)
        def comm():
            return NS(moe_config=NS(mc2_group=scope), mega_moe_symm_buffer=None,
                      get_symm_buffer_for_mega_moe=factory,
                      mega_moe_buffer_params=lambda mode, dtype: {'num_max_tokens_per_rank': 8})
        try:
            outcomes[rank] = func({Shape('mxfp', 384): comm()}, {Shape('mxfp', 128): comm()}, scope, True)
        except BaseException as exc:
            outcomes[rank] = type(exc).__name__ + ': ' + str(exc)
    threads = [threading.Thread(target=worker, args=(rank,), daemon=True) for rank in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(3)
    assert not any(t.is_alive() for t in threads)
    if fault:
        assert calls == [3, 4], (calls, outcomes)
        assert outcomes[0].startswith('RuntimeError: injected') and outcomes[1].startswith('BrokenBarrierError')
    else:
        assert calls == [4, 4] and outcomes == [True, True], (calls, outcomes)
    return {'sha': sha, 'fault': fault, 'collective_calls_by_rank': calls, 'outcomes': outcomes}


def probe_reload():
    sha = SHAS['reload_r1']
    config = NS(weight_nz_mode=1)
    torch = NS(float32='fp32', bfloat16='bf16', float16='fp16')
    env = {'get_ascend_config': lambda: config, 'torch': torch,
           'MIN_MATMUL_WEIGHT_NDIMS': 2, 'SINGLETON_DIM_SIZE': 1,
           'get_current_hardware_profile': lambda: NS(weight_layout_policy='config'),
           'WeightLayoutPolicy': NS(FORCE_NZ='force'),
           'set_current_vllm_config': lambda _: contextlib.nullcontext(),
           'envs': NS(VLLM_RELOAD_MODE='direct')}
    needs_nz = extract(sha, 'vllm_ascend/utils.py', '_should_trans_nz', env)
    check = extract(sha, 'vllm_ascend/worker/worker.py', '_check_nz_disabled', env)
    reload_fn = extract(sha, 'vllm_ascend/worker/worker.py', 'reload_weights', env)
    events = []
    worker = NS(vllm_config=NS(), model_runner=NS(reload_weights=lambda: events.append('reload')))
    worker._check_nz_disabled = MethodType(check, worker)
    cast = needs_nz(NS(dtype='bf16', is_meta=False, ndim=2, shape=(8, 8)))
    assert cast is False
    try:
        reload_fn(worker)
    except ValueError as exc:
        rejection = str(exc)
    else:
        raise AssertionError('R1 should reject default mode despite ND layout')
    assert events == []
    extract(SHAS['reload_r2'], 'vllm_ascend/worker/worker.py', 'reload_weights', env)(worker)
    assert events == ['reload']
    return {'bf16_needs_nz_at_mode1': cast, 'r1_error': rejection, 'r2_delegated': events}


def probe_fa3_guard():
    FIA, GDN, FA3 = object(), object(), object()
    class Hybrid:
        pass
    env = {'is_deepseek_v41': lambda _: False, 'MambaHybridModelState': Hybrid,
           'AscendAttentionBackend': FIA, 'AscendGDNFusedAttentionBackend': GDN,
           'AscendFA3Backend': FA3, 'QWEN_FA3_TARGETS': {'Qwen3_5ForConditionalGeneration'}}
    r1 = extract(SHAS['fa3_r1'], 'vllm_ascend/worker/v2/model_runner.py', '_can_skip_spec_cpu_length_sync', env.copy())
    r2 = extract(SHAS['fa3_r2'], 'vllm_ascend/worker/v2/model_runner.py', '_can_skip_spec_cpu_length_sync', env.copy())
    spec = NS(method='dflash', draft_model_config=NS(architectures=['DFlash2DraftModel']),
              parallel_drafting=True, enable_adaptive_verification=False)
    worker = NS(sync_spec_pp_cpu_counts=False,
                model_config=NS(hf_config=NS(), hf_text_config=NS(model_type='qwen3_5'), architecture='Qwen3_5ForConditionalGeneration'),
                model_state=Hybrid(), speculative_config=spec,
                speculator=NS(attn_backends={0: FA3}),
                parallel_config=NS(pipeline_parallel_size=1, prefill_context_parallel_size=1, decode_context_parallel_size=1),
                ascend_config=NS(kvpp_config=NS(size=1), sparse_kv_offload_config=NS(enabled=False)),
                vllm_config=NS(kv_transfer_config=None), _skip_fa3_cpu_length_sync=True)
    result = {}
    for label, backend in [('FIA', FIA), ('FA3', FA3)]:
        worker.attn_groups = [[NS(backend=backend), NS(backend=GDN)]]
        result[label] = {'r1_skip': r1(worker), 'r2_skip': r2(worker)}
    assert result == {'FIA': {'r1_skip': True, 'r2_skip': True}, 'FA3': {'r1_skip': False, 'r2_skip': True}}
    return result


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', type=Path, default=REPO)
    REPO = parser.parse_args().repo.resolve()
    result = {
        'scope': 'CPU Python-control-flow probes; NPU and native CANN failure incidence not tested',
        'mega': [probe_mega(SHAS[key], fault) for key in ['mega_r1', 'mega_r2'] for fault in [False, True]],
        'reload': probe_reload(),
        'fa3_snapshot_guard': probe_fa3_guard(),
    }
    print(json.dumps(result, indent=2, ensure_ascii=False))
