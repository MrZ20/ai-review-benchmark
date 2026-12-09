#!/usr/bin/env bash
set -euo pipefail
umask 077
export PATH="/shim:$PATH" GITHUB_WORKSPACE=/scratch/workspace RUNNER_TEMP=/scratch/temp
export GITHUB_EVENT_PATH=/records/event.json GITHUB_OUTPUT=/records/authorization-output
export GITHUB_SERVER_URL=https://local.invalid GITHUB_REPOSITORY=vllm-project/vllm-ascend
git config --global --add safe.directory /ascend-cache
git config --global --add safe.directory /vllm-cache
git config --global --add safe.directory /doc-quality-cache
git config --global url.file:///vllm-cache.insteadOf https://github.com/vllm-project/vllm.git

# The synthetic checkout contains the frozen trusted files. Its SHA is identical
# across all PRs/rounds; source under review lives in the separate head worktree.
git clone --quiet --no-checkout --branch base file:///ascend-cache "$GITHUB_WORKSPACE"
cd "$GITHUB_WORKSPACE"
git read-tree --empty
tar -xzf /frozen/code.tar.gz
git add -f AGENTS.md .github/agent-review .github/workflows/scripts/ai_review.py
tree=$(git write-tree)
trusted=$(GIT_AUTHOR_DATE=2000-01-01T00:00:00Z GIT_COMMITTER_DATE=2000-01-01T00:00:00Z \
    git -c user.name='Local review' -c user.email=local@example.invalid \
    commit-tree "$tree" -m 'Frozen review program and trusted rules')
git symbolic-ref HEAD refs/heads/review-program
git update-ref HEAD "$trusted"
export GITHUB_SHA="$trusted"
python3 -m venv --without-pip --system-site-packages /scratch/venv
source /scratch/venv/bin/activate
script="$GITHUB_WORKSPACE/.github/workflows/scripts/ai_review.py"
if [[ "$BENCH_ROUND" == R1 ]]; then
    printf '{"action":"labeled","pull_request":{"number":%d},"sender":{"login":"MrZ20","type":"User"}}\n' \
        "$REVIEW_PR" > "$GITHUB_EVENT_PATH"
fi
python3 "$script" authorize
AI_REVIEW_REQUEST=$(sed -n 's/^request=//p' "$GITHUB_OUTPUT")
test -n "$AI_REVIEW_REQUEST"
export AI_REVIEW_REQUEST
if [[ "$BENCH_MODE" == preflight ]]; then
    # Exercise the frozen production evidence path with external networking disabled.
    python3 - "$script" <<'PY'
import importlib.util
import os
import sys
from pathlib import Path
spec = importlib.util.spec_from_file_location("ai_review", sys.argv[1])
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
repo, pr = "repos/" + os.environ["GITHUB_REPOSITORY"], int(os.environ["REVIEW_PR"])
summary_id, state = module.load_state(repo, pr)
interactions = module.collect_interactions(repo, pr, state)
output = Path(os.environ["RUNNER_TEMP"]) / "ai-review" / (os.environ["GITHUB_RUN_ID"] + "-" + os.environ["GITHUB_RUN_ATTEMPT"])
pull = module.gh(f"{repo}/pulls/{pr}")
manifest = module.collect_context(Path.cwd(), output, pull, state, interactions)
if os.environ["BENCH_ROUND"] == "R1":
    # An explicit dummy result exercises summary persistence for an offline R2 preflight.
    state.update(session_run_id=os.environ["GITHUB_RUN_ID"], base=pull["base"]["sha"], head=pull["head"]["sha"])
    result = dict(summary="Offline context preflight only", findings=[], updates=[], responses=[],
                  coverage_complete=True, requires_human=False, unfinished_work=[])
    module.publish_round(repo, pr, state, summary_id, result, manifest, interactions, output)
PY
else
    python3 -u "$script" review >"/records/artifact/review.log" 2>&1
fi
