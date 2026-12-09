#!/usr/bin/env bash
set -euo pipefail
umask 077

batch=$(realpath "$1")
pr=$2
round=${3:-R1}
attempt=${4:-1}
mode=${5:-review}
image=vllm-ascend:ai-review-local-v2
input="$batch/inputs/pr/$pr"
case "$round" in R1) suffix='' ;; R2) suffix=-r2; input="$input/r2" ;; *) exit 2 ;; esac
case "$mode" in review) root="$batch/runs" ;; preflight) root="$batch/preflight" ;; *) exit 2 ;; esac
started=$(date -u +%FT%TZ)
mkdir -p "$root/$pr/$round" "$batch/work"
run="$root/$pr/$round/attempt-$attempt"
mkdir "$run" "$run/artifact"
scratch=$(mktemp -d "$batch/work/pr-$pr.XXXXXXXX")

finish() {
    local rc=$? redact_rc=0
    trap - EXIT
    set +e
    if [[ -f "$scratch/redact.py" && -n "${AI_REVIEW_KEY:-}" ]]; then
        docker run --rm --network none --env AI_REVIEW_KEY \
            -v "$scratch/redact.py:/redact.py:ro" -v "$run:/records" \
            "$image" python3 /redact.py redact-artifact /records || redact_rc=$?
    fi
    unset AI_REVIEW_KEY
    rm -rf -- "$scratch"
    printf '{"pr":%d,"round":"%s","attempt":%d,"mode":"%s","started_at":"%s","ended_at":"%s","review_exit":%d,"redact_exit":%d}\n' \
        "$pr" "$round" "$attempt" "$mode" "$started" "$(date -u +%FT%TZ)" "$rc" "$redact_rc" > "$run/status.json.tmp"
    mv "$run/status.json.tmp" "$run/status.json"
    printf 'PR #%s %s attempt %s finished (runner=%d, redaction=%d)\n' "$pr" "$round" "$attempt" "$rc" "$redact_rc"
    if (( rc )); then exit "$rc"; fi
    exit "$redact_rc"
}
trap finish EXIT

net=()
if [[ "$mode" == review ]]; then
    set -a
    source /root/.config/ai-review/gateway.env
    set +a
    AI_REVIEW_KEY=$(cat /root/.config/ai-review/ark-key)
    export AI_REVIEW_KEY
else
    net=(--network none)
fi
EXPECTED_UPSTREAM_SHA=$(cat "$input/upstream.sha")
export EXPECTED_UPSTREAM_SHA AI_REVIEW_MAX_REVIEWERS=3 REVIEW_PR="$pr" BENCH_ROUND="$round" BENCH_MODE="$mode"
tar -xOzf "$batch/code.tar.gz" .github/workflows/scripts/ai_review.py > "$scratch/redact.py"

{
    # Only current and previously reviewed commits enter this round's two remotes.
    shared=$(realpath "$batch/inputs/ascend.git")
    upstream=$(realpath "$batch/inputs/vllm.git")
    export GIT_CONFIG_COUNT=2 GIT_CONFIG_KEY_0=safe.directory GIT_CONFIG_VALUE_0="$shared"
    export GIT_CONFIG_KEY_1=safe.directory GIT_CONFIG_VALUE_1="$upstream"
    base=$(git -C "$shared" rev-parse "refs/heads/base-$pr$suffix")
    head=$(git -C "$shared" rev-parse "refs/heads/head-$pr$suffix")
    tips=("$base" "$head")
    if [[ "$round" == R2 ]]; then
        first_base=$(git -C "$shared" rev-parse "refs/heads/base-$pr")
        first_head=$(git -C "$shared" rev-parse "refs/heads/head-$pr")
        tips+=("$first_base" "$first_head")
    fi
    boundary=$(git -C "$shared" merge-base --octopus "${tips[@]}")
    view="$scratch/view.git"
    git init --quiet --bare "$view"
    realpath "$shared/objects" > "$view/objects/info/alternates"
    # Stop at every parent on the boundary, including side parents of merges.
    { printf '%s\n' "$boundary"; git -C "$shared" rev-list --ancestry-path --boundary "${tips[@]}" "^$boundary" | sed -n 's/^-//p'; } | sort -u > "$view/shallow"
    git -C "$view" update-ref refs/heads/base "$base"
    git -C "$view" update-ref refs/heads/head "$head"
    if [[ "$round" == R2 ]]; then
        git -C "$view" update-ref refs/heads/first-base "$first_base"
        git -C "$view" update-ref refs/heads/first-head "$first_head"
    fi
    git init --quiet --bare "$scratch/ascend.git"
    git -C "$scratch/ascend.git" fetch --quiet --no-tags --update-shallow "file://$view" 'refs/heads/*:refs/heads/*'
    git -C "$scratch/ascend.git" symbolic-ref HEAD refs/heads/base
    git init --quiet --bare "$scratch/vllm.git"
    git -C "$scratch/vllm.git" fetch --quiet --depth=1 --no-tags --update-shallow \
        "file://$upstream" "$EXPECTED_UPSTREAM_SHA:refs/heads/snapshot"
    git -C "$scratch/vllm.git" symbolic-ref HEAD refs/heads/snapshot
    export GITHUB_RUN_ID="$pr" GITHUB_RUN_ATTEMPT="$attempt"
    if [[ "$round" == R2 ]]; then GITHUB_RUN_ID="${pr}02"; fi
    output_id="$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT"
    mkdir -p "$scratch/work/temp/ai-review/$output_id"
    pull="$input/pull.json"
    if [[ "$round" == R2 ]]; then
        python3 "$batch/harness/followup.py" "$root/$pr/R1" "$input" "$run" "$scratch/pull.json"
        pull="$scratch/pull.json"
    fi
    [[ ! -f "$batch/jobs/daily-quota.json" ]] || exit 75
    docker run --rm --init "${net[@]}" --name "$(basename "$batch")-pr-$pr-$round-a$attempt" \
        --env GITHUB_RUN_ID --env GITHUB_RUN_ATTEMPT --env REVIEW_PR --env EXPECTED_UPSTREAM_SHA --env AI_REVIEW_API --env AI_REVIEW_MODEL \
        --env AI_REVIEW_KEY --env AI_REVIEW_MAX_REVIEWERS --env BENCH_ROUND --env BENCH_MODE \
        --env DOC_QUALITY_USERNAME=offline --env DOC_QUALITY_TOKEN=offline \
        --env GIT_CONFIG_COUNT=1 --env GIT_CONFIG_KEY_0=url.file:///doc-quality-cache.insteadOf \
        --env GIT_CONFIG_VALUE_0=https://gitcode.com/ascend-ci/doc-quality.git \
        -v "$batch/inputs/doc-quality.git:/doc-quality-cache:ro" \
        -v "$batch/harness/shim:/shim:ro" -v "$batch/harness/run-container.sh:/run-container.sh:ro" \
        -v "$batch/code.tar.gz:/frozen/code.tar.gz:ro" -v "$pull:/frozen/pull.json:ro" \
        -v "$scratch/ascend.git:/ascend-cache:ro" -v "$scratch/vllm.git:/vllm-cache:ro" \
        -v "$scratch/work:/scratch" -v "$run:/records" \
        -v "$run/artifact:/scratch/temp/ai-review/$output_id" \
        "$image" /bin/bash /run-container.sh
} >"$run/launcher.log" 2>&1
