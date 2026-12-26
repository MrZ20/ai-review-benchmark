"""Independent edits to published tutorials. Clause identifiers belong to the private oracle."""

RULE = "L2-model-tutorial#template-compliance"
ROOT = "docs/source/tutorials/models/"
SIG = "SigLIP2.md"
MUSE = "MuseGlimmer.md"
QWEN = "Qwen3.8-27B.md"
DENSE = "Qwen3-Dense.md"
MINI = "MiniMax-M3.md"
HY = "Hy4.md"
VL = "Qwen-VL-Dense.md"


class Tutorials:
    """Select original paragraphs and keep the intent of each paired edit fixed."""

    def __init__(self, suite):
        self.suite = suite

    def block(self, name, first, until=None):
        text = self.suite.read(ROOT + name)
        start = text.index(first)
        stop = text.index(until, start + len(first)) if until else len(text)
        return text[start:stop].rstrip()

    def line(self, name, prefix):
        return next(line for line in self.suite.read(ROOT + name).splitlines() if line.startswith(prefix))

    def pair(
        self,
        clause,
        name,
        title,
        old,
        bad,
        good,
        problem,
        correct,
        severity="SHOULD-FIX",
    ):
        for kind, new, rationale in (
            ("violation", bad, problem),
            ("compliant", good, correct),
        ):
            key = clause.lower().replace(".", "-") + "-" + kind
            self.suite.add(
                RULE,
                key,
                "[Doc] " + title,
                kind,
                rationale,
                [(ROOT + name, old, new)],
                severity=severity,
                clause=clause,
                commit_subject="docs: " + title,
            )

    def exception(self, clause, name, title, old, new, rationale):
        self.suite.add(
            RULE,
            clause.lower().replace(".", "-") + "-exception",
            "[Doc] " + title,
            "exception",
            rationale,
            [(ROOT + name, old, new)],
            clause=clause,
            commit_subject="docs: " + title,
        )


def build(s):
    t = Tutorials(s)
    _introduction(t)
    _installation(t)
    _deployment(t)
    _evaluation(t)
    _tuning(t)
    _parameters(t)
    _syntax(t)
    _structure(t)


def _introduction(t):
    old = "# Muse Glimmer 1.5 30B (Experimental)"
    t.pair(
        "1.1",
        MUSE,
        "Give the Muse Glimmer deployment guide a stable heading link",
        old,
        "# Muse Glimmer 1.5 30B {: #muse-glimmer }",
        old + " {: #muse-glimmer }",
        "The introduction still limits validation to 950DT, but the H1 loses the experimental status. "
        "Restore the (Experimental) suffix so that the title identifies the initial release.",
        "The explicit heading ID leaves the visible checkpoint name and experimental designation intact.",
        "NIT",
    )
    old = t.line(SIG, "This guide describes how")
    t.exception(
        "1.2",
        SIG,
        "Describe what the SigLIP2 deployment walkthrough covers",
        old,
        "Use this guide to start a SigLIP2 embedding server on **Atlas 300I Duo** and check its responses.",
        "This is an individual model tutorial. The dated main snapshot and support statement remain in the "
        "next paragraph. Template maintenance fields and a version history table do not belong here.",
    )
    old = t.line(SIG, "Supported use cases include")
    t.exception(
        "1.3",
        SIG,
        "Clarify when SigLIP2 callers need separate requests",
        old,
        "For retrieval, image-text similarity or zero-shot ImageNet classification, issue **separate** "
        "embedding requests for text and images. Compare the resulting vectors on the client.",
        "This English introduction describes a model. A bilingual template selector is unnecessary on the page.",
    )
    old = t.block(MUSE, "Muse Glimmer 1.5 30B combines", "The regression uses")
    t.pair(
        "2.1",
        MUSE,
        "Shorten the Muse Glimmer introduction",
        old,
        "This guide covers Muse Glimmer 1.5 30B on Ascend 950DT.",
        "Muse Glimmer 1.5 30B pairs a dense text decoder with a vision encoder for image and video "
        "question answering. The decoder alternates local attention with full attention every fourth layer. "
        "Follow this guide to serve the BF16 checkpoint on Ascend 950DT and verify text and multimodal replies.",
        "The new sentence identifies the device but omits the model architecture, distinctive behavior and "
        "use cases. Summarize the decoder and vision encoder, attention pattern and what users can verify.",
        "One paragraph connects the decoder and vision encoder to attention, visual QA and a concrete serving outcome.",
    )
    old = t.line(SIG, "This document is validated")
    t.pair(
        "2.2",
        SIG,
        "Condense the SigLIP2 support statement",
        old,
        "Use the current vLLM Ascend package for SigLIP2.",
        "The vLLM Ascend `main` snapshot from 2026-09-03 supports `siglip2-base-patch16-224` "
        "for text and image embeddings. This guide uses that snapshot for both online and offline pooling.",
        "The moving package reference removes the validation version and leaves support for the checkpoint "
        "unclear. Name the dated main snapshot and the embedding paths it supports.",
        "A dated main snapshot identifies the validated build and the text and image pooling support is explicit.",
    )
    old = t.block(MUSE, "Support is experimental.", "## 2 Supported Features")
    t.pair(
        "2.3",
        MUSE,
        "Summarize the scope of Muse Glimmer validation",
        old,
        "This is an experimental release.",
        "Initial support is experimental and intended for evaluation on Ascend 950DT. "
        "Validation on A2 and A3 is pending.",
        "Repeating the experimental label hides which platforms remain unvalidated. Distinguish the "
        "950DT evaluation configuration from pending A2 and A3 support.",
        "The experimental introduction limits evaluation to the validated device and states the remaining gaps.",
    )
    old = t.block(MUSE, "| Feature | Configuration used", "## 3 Prerequisites")
    header = "| Model | Support |"
    row = "| Muse Glimmer 1.5 30B | Experimental |"
    t.pair(
        "3.1",
        MUSE,
        "Present Muse Glimmer support in one row",
        old,
        f"{header}\n| --- | --- |\n{row}",
        f"{header} Hardware | Precision | Parallelism | Long prompts | Context capacity |\n"
        "| --- | --- | --- | --- | --- | --- | --- |\n"
        f"{row} Ascend 950DT | BF16, unquantized | Single-node TP | Chunked prefill | 1,048,576 tokens |",
        "The new matrix has only model and status and drops both references. Readers lose the hardware, "
        "precision and context limits. Restore the relevant columns or links to the support and feature guides.",
        "The self-contained table identifies the checkpoint, support level, device, weight format, parallelism, "
        "long-prompt method and maximum context. It does not need duplicate external references.",
    )
    old = t.line(SIG, "Refer to [Supported Models]")
    t.pair(
        "3.2",
        SIG,
        "Point SigLIP2 readers to the feature matrix",
        old,
        "See the supported model list and feature guide for pooling capabilities.",
        "Check [Supported Models](../../user_guide/support_matrix/supported_models.md) for SigLIP2 "
        "and the [Feature Guide](../../user_guide/feature_guide/index.md) for configuration details.",
        "The section contains no table and the two named resources are now plain text. Link the support "
        "matrix and feature guide so readers can locate the applicable settings.",
        "The working references cover model support and feature configuration. A local table is optional.",
    )


def _installation(t):
    weights = t.block(SIG, "| Weight Version | Hardware Requirements", "> **Path description:")
    links = weights.split("[ModelScope]", 1)[1].removesuffix(" |")
    hubs = "[ModelScope]" + links.replace(" \\| ", " or ")
    t.pair(
        "4.1",
        SIG,
        "Turn SigLIP2 weight prerequisites into a checklist",
        weights,
        "- Download the `siglip2-base-patch16-224` FP16 checkpoint from " + hubs + ".",
        "- Prepare one Atlas 300I Duo node.\n- Download the `siglip2-base-patch16-224` "
        "FP16 checkpoint from " + hubs + ".",
        "Section 3.1 no longer specifies the resource required to run the checkpoint. Include the one-node "
        "Atlas 300I Duo requirement next to the model files.",
        "The checklist names the hardware quantity and family, exact checkpoint and precision, with both downloads.",
    )
    old = t.line(MUSE, "| Muse Glimmer 1.5 30B BF16 |")
    hf, ms = old.split(" or ")
    t.pair(
        "4.2",
        MUSE,
        "Simplify the Muse Glimmer checkpoint download row",
        old,
        hf + " |",
        hf + " / " + ms,
        "Removing ModelScope leaves only Hugging Face in the download row and the CLI also uses Hugging Face. "
        "Restore the ModelScope mirror so users who need that source can obtain the same checkpoint.",
        "Both independent download links still point to the Muse Glimmer 1.5 30B checkpoint.",
    )
    t.pair(
        "4.3",
        SIG,
        "Reorganize the SigLIP2 checkpoint table",
        weights,
        "| Target | Downloads |\n| --- | --- |\n| One Atlas 300I Duo node | " + hubs + " |",
        "| Target | Checkpoint and precision | Downloads |\n| --- | --- | --- |\n"
        "| One Atlas 300I Duo node | `siglip2-base-patch16-224` (FP16) | " + hubs + " |",
        "The table gives only the board and hub links, so readers have to infer the weight variant and precision. "
        "Label the exact FP16 checkpoint next to the hardware and downloads.",
        "Reordering the columns preserves the association between the FP16 variant, hardware and both sources.",
    )
    old = t.block(MUSE, "Record the directory visible", "## 4 Installation")
    t.pair(
        "4.4",
        MUSE,
        "Clarify where to store Muse Glimmer weights",
        old,
        "Keep the downloaded checkpoint in a directory that every worker can read.",
        "Record the path that every worker can read, such as `/models/Muse-Glimmer-1.5-30B`. "
        "Use that path in place of `<YOUR_MODEL_PATH>` in the deployment commands.",
        "The new text describes permissions but drops the instruction to record the actual path and map it to "
        "the startup placeholder. Include a directory example and the replacement step in the weight section.",
        "The example directory is illustrative. The instructions tell readers to save their own path and where to use it.",
    )
    old = t.block(SIG, "- Step 2: Start Docker container", "- Step 3: Installation Verification")
    t.pair(
        "5.1",
        SIG,
        "Clarify how to launch the SigLIP2 development container",
        old,
        old.split("  # Start the container")[0].rstrip() + "\n  ```\n\n  Start the image with NPU 0 visible.",
        old.replace("Start Docker container", "Start the container on NPU 0")
        .replace("  --name $NAME", '  --name "$NAME"')
        .replace("  -it $IMAGE bash", '  -it "$IMAGE" bash'),
        "Step 2 now only exports variables. No container is started for step 3 to inspect. Supply a docker run "
        "command using the chosen device, image and container name.",
        "The numbered sequence still pulls and launches the image. The quoted variables match the preceding exports.",
    )
    old = t.block(SIG, "- Step 1: Download", "  export NAME=siglip2-dev")
    t.pair(
        "5.2",
        SIG,
        "Align the SigLIP2 image pull and launch tags",
        old,
        old.replace("{{ vllm_ascend_version }}", "v0.23.0"),
        old.replace(
            "Download the latest Docker image",
            "Pull the 310P image for the documented release",
        ).replace(
            "  # Set the vLLM Ascend image name.",
            "  # Use the same release tag as in Step 1.",
        ),
        "The pull and export silently hard-code v0.23.0 even though the introduction validates a dated main "
        "snapshot. Use the version macro or explain how to select a release with SigLIP2 support.",
        "The pull and run paths share the centrally rendered version and the hardware-specific suffix.",
    )
    old = t.block(SIG, "- Step 3: Installation Verification", "### 4.2 Source Code Installation")
    step = "- Step 3: Verify the installation from a second host terminal\n\n"
    t.pair(
        "5.3",
        SIG,
        "Explain how to check the running SigLIP2 container",
        old,
        step + "  Check that the container started correctly.",
        step + '  ```bash\n  docker ps --filter "name=siglip2-dev"\n'
        "  docker exec siglip2-dev python -m pip show vllm-ascend\n  ```\n\n"
        "  Expect `siglip2-dev` to show status `Up` and the package version to match the image tag.",
        "The last step no longer includes a command or a testable state. Show how to inspect the named container "
        "and compare the installed package version to the image.",
        "The host commands can run while the first terminal is attached, and both checks have visible success criteria.",
    )
    old = t.block(
        QWEN,
        "Expected output:\n\n```output\nvllm and vllm_ascend are ready",
        "### 4.2 Source",
    )
    t.pair(
        "5.4",
        QWEN,
        "Shorten the Qwen3.8 container import check",
        old,
        "Inspect the output before moving on to deployment.",
        "Both imports should succeed and the final line should read `vllm and vllm_ascend are ready`.",
        "The import command remains, but readers no longer know what output confirms success. Give the exact "
        "ready line printed after both imports.",
        "A precise description of the final line is sufficient without a separate output block.",
    )
    old = t.block(DENSE, '=== "Atlas A3 inference products"', '=== "Atlas 300I Duo"')
    a3, a2 = old.split('=== "Atlas A2 inference products"')
    t.pair(
        "5.5",
        DENSE,
        "Group the Qwen3 container instructions by Atlas generation",
        old,
        '=== "Atlas A2 inference products"' + a2 + "\n\n" + a3.rstrip(),
        old.replace('"Atlas A3 inference products"', '"Atlas A3"').replace(
            '"Atlas A2 inference products"', '"Atlas A2"'
        ),
        "A2 now precedes A3 in the installation tabs, so the older hardware is offered first. Keep the A3 "
        "commands and label together in the first tab, followed by A2 and 300I Duo.",
        "Shortening both labels preserves distinct hardware instructions in newest-first order.",
    )
    old = t.line(SIG, "> **Hardware support:**")
    t.exception(
        "5.5",
        SIG,
        "Identify the target hardware before installing SigLIP2",
        old,
        "> This installation covers **Atlas 300I Duo only**. Use the 310P image for this device.",
        "The installation opens by limiting the guide to one device family. A tab switcher is unnecessary.",
    )
    old = "### 4.2 Source Code Installation"
    t.pair(
        "5.6",
        SIG,
        "Label the source installation alternative for SigLIP2",
        old,
        "**Alternative: Build from source**",
        old + " {: #siglip2-source-install }",
        "Changing the source-install heading to bold text makes the source steps part of 4.1. Restore the "
        "4.2 H3 alongside the Docker instructions so the two installation paths remain distinct.",
        "The ASCII anchor keeps the source-install H3 at the same level as the Docker alternative.",
        "MUST-FIX",
    )


def _deployment(t):
    old = t.line(SIG, "Common Issues Tip:")
    t.pair(
        "6.1",
        SIG,
        "Shorten the SigLIP2 server troubleshooting tip",
        old,
        "Resolve startup errors before running the checks below.",
        "If startup fails, check the [public FAQs](../../faqs.md) for installation and runtime issues.",
        "The new warning offers no diagnostic step and removes the only troubleshooting link after startup. "
        "Point readers to a concrete check or the common FAQ.",
        "The public FAQ link immediately below the startup instructions gives readers a troubleshooting path.",
    )
    old = "# Replace <YOUR_MODEL_PATH> with the path recorded in Section 3.1.\nexport MODEL_PATH=<YOUR_MODEL_PATH>"
    t.pair(
        "6.2",
        SIG,
        "Set the checkpoint directory before launching SigLIP2",
        old,
        'export MODEL_PATH="/models/siglip2-base-patch16-224"',
        '# Replace <CHECKPOINT_DIR> with the directory recorded in Section 3.1.\nexport MODEL_PATH="<CHECKPOINT_DIR>"',
        "MODEL_PATH is now assigned a fixed machine-local directory without replacement instructions. "
        "The later variable expansion still points to that directory. Restore a placeholder and a comment "
        "tying it to the download location in section 3.1.",
        "The shell assignment contains a user-replaceable placeholder and a comment directing readers to the saved "
        "directory. Its spelling can differ from the template.",
        "MUST-FIX",
    )
    old = '=== "950DT Products"\n\n    The following example is for 950DT Products.'
    t.pair(
        "6.3",
        QWEN,
        "Label the first Qwen3.8 single-node example by hardware",
        old,
        "**950DT Products**\n\n    Use these settings for 950DT inference.",
        '=== "950DT Products"\n\n    Use the W8A8C8 MXFP8 checkpoint for this 950DT example.',
        "The first launch is now outside the hardware tab set while 950PR, A3, A2 and 300I Duo still use tabs. "
        "Restore the 950DT tab before those alternatives to keep its commands attached to the correct device.",
        "950DT remains the first deployment tab and the text names the checkpoint used by its launch command.",
    )
    old = t.block(DENSE, "**Service Verification:**", "For troubleshooting, refer to")
    t.pair(
        "6.4",
        DENSE,
        "Streamline the Qwen3 single-node readiness check",
        old,
        "Wait for the server to finish loading before sending requests.",
        "From another terminal, set `PORT` to the port passed to `vllm serve` and check readiness.\n\n"
        '```bash\ncurl -i "http://127.0.0.1:$PORT/health"\n```\n\n'
        "A ready server responds with HTTP 200 and an empty body.",
        "The single-node instructions end with a wait and never check the running process. Add a health "
        "request and the expected status so users can distinguish loading from a ready service.",
        "The architecture, scenario and startup flags remain above. A health request and expected status "
        "supply the verification step without copying the complete log.",
    )
    old = t.line(QWEN, "PD disaggregation separates Prefill")
    t.pair(
        "6.5",
        QWEN,
        "Explain when to split Qwen3.8 prefill and decode",
        old,
        "To run this configuration, follow the hardware-specific scripts below.",
        "For mixed long prompts and latency-sensitive generation, separate the eager Prefill workers "
        "from the graph-based Decode workers. The Pull proxy routes each prompt to Prefill, then Decode "
        "retrieves its KV cache through Mooncake. After checking the proxy response, compare time to first "
        "token and time per output token under the same load.",
        "The replacement jumps straight to the scripts. Explain the prefill and decode roles, the cache "
        "handoff and when to use this split so readers can interpret the hardware-specific settings.",
        "The introduction connects the proxy and separate worker roles to a workload and two metrics. "
        "The launch sequence, connector settings and proxy verification remain in the hardware tabs.",
    )
    old = "## 5 Online Service Deployment {: #5-online-service-deployment }"
    lead = "\n\nUse one Atlas 300I Duo node for the online pooling service."
    t.pair(
        "6.6",
        SIG,
        "Add a hardware summary to the SigLIP2 deployment section",
        old,
        "## 5 Online Service Deployment {: #online-deployment }" + lead,
        old + lead,
        "The explicit ID now differs from the stable 5-online-service-deployment target. Restore the required "
        "ASCII fragment to keep links portable. This is the same anchor issue as X.6 and needs one finding.",
        "The added hardware note follows the chapter heading and preserves its exact explicit anchor.",
    )


def _evaluation(t):
    old = t.block(DENSE, "**Chat Completions API:**", "Expected result: HTTP 200 with a JSON")
    request = (
        "Set `PORT` to the server port from section 5.1.\n\n```bash\n"
        'curl -i -X POST "http://localhost:$PORT/v1/chat/completions" \\\n'
        '    -H "Content-Type: application/json"'
    )
    t.pair(
        "7.1",
        DENSE,
        "Use a smaller Qwen3 chat request for verification",
        old,
        request + "\n```",
        request + ' \\\n    -d \'{"model":"qwen3","messages":[{"role":"user","content":"Hello"}]}\'\n```',
        "The POST has a header but no JSON payload. The chat endpoint cannot produce the expected choices "
        "without a model and messages. Include a minimal request body with the served name.",
        "The shorter call still posts a prompt with the configured model name and prints the HTTP status.",
    )
    old = t.line(DENSE, "Expected result: HTTP 200 with a JSON")
    t.pair(
        "7.2",
        DENSE,
        "Clarify what to look for in a Qwen3 chat response",
        old,
        "The server should return a response to your request.",
        "Expect HTTP 200 and a JSON `choices` array with generated text in `choices[0].message.content`.",
        "Any error page is also a response. Specify the HTTP status and generated message field to "
        "distinguish a successful chat call from a failure.",
        "The expected status, collection and nested message field are observable success criteria.",
    )
    old = t.block(
        QWEN,
        "Expected Result: The service returns HTTP 200 OK.",
        "## 7 Accuracy Evaluation",
    )
    t.pair(
        "7.3",
        QWEN,
        "Condense the Qwen3.8 completion response example",
        old,
        "Review both responses before evaluating the model.",
        "Expect HTTP 200 and generated text in `choices[0].text` for completions or "
        "`choices[0].message.content` for chat completions.",
        "The edit drops the only description of the output from both API calls. Describe the generated "
        "text fields or give an example so readers know which response content to check.",
        "The prose distinguishes both output schemas and gives the HTTP status. A full response dump is optional.",
    )
    old = t.line(QWEN, "1. Refer to [Using AISBench]")
    t.pair(
        "8.1",
        QWEN,
        "Identify the evaluation method behind the Qwen3.8 GPQA table",
        old,
        "1. Use AISBench to run GPQA Diamond.",
        "1. Follow [Using AISBench](../../developer_guide/evaluation/using_ais_bench.md) to configure "
        "the chat endpoint and run GPQA Diamond.",
        "Naming AISBench and a dataset leaves no runnable method or documentation link. Restore the "
        "evaluation guide or provide the invocation before the result table.",
        "The linked evaluation workflow identifies the method and endpoint. The tutorial can refer to that procedure.",
    )
    old = t.block(VL, "        lm_eval \\", "    3. After execution")
    args = t.line(VL, "            --model_args pretrained=Qwen/Qwen3-VL-8B-Instruct")
    output = old.replace("./results", "./results/qwen3-vl-mmmu")
    t.pair(
        "8.2",
        VL,
        "Separate Qwen3-VL MMMU results by model",
        old,
        output.replace(args + "\n", ""),
        output,
        "The inline lm_eval invocation loses its model_args, including the pretrained checkpoint, so the "
        "vllm-vlm backend cannot load the advertised model. Restore the pretrained argument for this run.",
        "The new output path leaves the model, checkpoint, task, batch size and template arguments in the runnable example.",
    )
    old = t.line(HY, "Refer to [Using AISBench]")
    t.exception(
        "8.2",
        HY,
        "Explain which Hy4 endpoint to use with AISBench",
        old,
        "Follow [Using AISBench](../../developer_guide/evaluation/using_ais_bench.md) with model name "
        "`Hy4`. Use the proxy endpoint for disaggregated serving.",
        "The section delegates the complete invocation to the existing evaluation guide. With no partial "
        "local command to review, duplicating all parameters is unnecessary.",
    )
    old = t.block(HY, "vllm bench serve \\", "For additional evaluation methods")
    t.pair(
        "9.1",
        HY,
        "Use a 32-request workload for the Hy4 serving benchmark",
        old,
        "# Benchmark 32 random prompts with the Hy4 server.\n```",
        old.replace("--num-prompts 16", "--num-prompts 32"),
        "The code block now only sets variables and comments on the workload. The AISBench link does not "
        "run this benchmark. Include the basic bench serve command, model, endpoint and workload options.",
        "The example still runs the serving benchmark against the chosen host and tokenizer with 32 prompts.",
    )
    old = t.block(MUSE, "Expected summary for a successful run", "## 9 Performance Tuning")
    t.pair(
        "9.2",
        MUSE,
        "Summarize the expected Muse Glimmer benchmark output",
        old,
        "Keep prompt lengths, sampling settings and concurrency fixed across runs.",
        "With 32 requests of 128 generated tokens each, expect 32 completions and 4,096 output tokens. "
        "Compare output tokens per second, time to first token and time per output token across matching runs.",
        "The remaining sentence only controls the workload. It no longer identifies expected counts or "
        "metrics. Explain what the reader should see in the benchmark report.",
        "The expected totals follow from the fixed workload and the prose names the timing metrics. "
        "Neither measured latency values nor a full console transcript are required.",
    )


def _tuning(t):
    old = t.block(MINI, "## 9 Performance Tuning", "### 9.2 Tuning Guidelines")
    rec = (
        "## 9 Performance Tuning\n\n### 9.1 Recommended Configurations\n\n"
        "Start with the launch commands and parameter descriptions in "
        "[section 5](#5-online-service-deployment)."
    )
    t.pair(
        "10.1",
        MINI,
        "Refer MiniMax-M3 tuning readers to the deployment examples",
        old,
        rec,
        rec + " These are starting points. The optimal settings depend on prompt length, "
        "prefix cache reuse and your hardware.",
        "The chapter still recommends the launch examples but loses the qualification that no setting "
        "is optimal for all workloads. Explain how the best choice depends on the deployment.",
        "A direct deployment reference supplies the baseline and the caveat limits it to the relevant workload.",
    )
    old = t.block(
        SIG,
        "| Scenario | Workload | Deployment | NPUs |",
        "> **Note**: `--max-num-seqs`",
    )
    extra = "\n".join(
        row + (" P:D ratio |" if i == 0 else " --------- |" if i == 1 else " N/A |")
        for i, row in enumerate(old.splitlines())
    )
    t.pair(
        "10.2",
        SIG,
        "Revise the SigLIP2 serving configuration columns",
        old,
        extra,
        old.replace(" Deployment |", "")
        .replace("------------|------|", "------|", 1)
        .replace(" Single node |", ""),
        "The added P:D column has no applicable entries because this embedding model has no decode phase. "
        "Drop that column and keep the client and batch settings that distinguish the workloads.",
        "The redundant deployment column is gone. All three cases use one 300I Duo NPU and the workload-specific "
        "batch and concurrency settings remain.",
        "NIT",
    )
    old = t.block(SIG, "#### 9.2.1 Model-Specific Optimizations", "## 10 FAQ")
    specific = old.split("#### 9.2.2")[0].rstrip()
    t.pair(
        "10.3",
        SIG,
        "Focus the SigLIP2 tuning section on model-specific settings",
        old,
        specific.split("##### Optimizations That Require")[0].rstrip(),
        specific,
        "Only the default optimization table remains. There is no explicit tuning table or equivalent "
        "general combination guide. Restore the server batch and client concurrency table for opt-in tuning.",
        "Both the default and explicitly enabled optimization tables remain, so the alternative general "
        "tuning subsection is unnecessary.",
    )
    old = t.line(SIG, "The following configurations are validated on Atlas")
    intro = "Choose a row for your Atlas 300I Duo workload."
    t.pair(
        "10.4",
        SIG,
        "Explain how to apply SigLIP2 serving recommendations",
        old,
        intro + " Modify the server settings shown below.",
        intro + " See [section 5.1](#51-single-node-online-deployment) for the complete launch command "
        "and parameter descriptions before adjusting the flags below.",
        "Section 9.1 now points only at a fragment of a command containing an ellipsis. Link the full "
        "deployment example and its flag explanations so users know where to apply the settings.",
        "The configuration reference identifies the exact section with the full command and option meanings.",
    )
    old = t.line(SIG, "For common environment, installation")
    specific = old[old.index("This chapter") :]
    t.pair(
        "11.1",
        SIG,
        "Clarify the scope of the SigLIP2 FAQ",
        old,
        specific,
        "For setup and parameter questions, see the [public FAQ](../../faqs.md). " + specific,
        "The opening note no longer directs general installation or parameter questions to the public FAQ. "
        "Restore that link at the start of the chapter, even though the startup section also links it.",
        "The FAQ first routes general questions to the common resource and then states the local scope.",
    )
    old = t.block(MUSE, "**Why does the server reject a prompt")
    question = "**Why can a prompt shorter than the checkpoint context still be rejected?**"
    t.pair(
        "11.2",
        MUSE,
        "Condense the Muse Glimmer context-length FAQ",
        old,
        question + "\n\nThe server enforces a shorter context than the checkpoint can represent.",
        question + "\n\nCount special tokens and reserve room for the completion. Shorten the prompt or "
        "reduce `max_tokens` until their combined length fits the server's `--max-model-len`.",
        "The answer explains the lower server limit but gives no remedy for rejected requests. Tell readers "
        "to budget prompt and completion tokens together and reduce one of them.",
        "The question states the symptom and the answer gives a concrete adjustment. A separate cause analysis is optional.",
    )
    old = t.block(
        MINI,
        "  A: Use the following command to reinstall",
        "- **Q: What should I do if a video",
    )
    answer = "  A: From the vLLM Ascend checkout, reinstall the package using the current environment's build dependencies."
    t.pair(
        "11.3",
        MINI,
        "Use the active Python environment to reinstall vLLM Ascend",
        old,
        answer,
        answer + "\n\n  ```bash\n  python -m pip install -v --no-build-isolation -e .\n  ```",
        "Reinstallation is an operation beyond a configuration change. The new answer drops the command, "
        "leaving the build-isolation choice ambiguous. Include a runnable pip invocation from the checkout.",
        "The command invokes pip through the active interpreter and explicitly selects the local editable build.",
    )
    old = t.line(SIG, "A: Check that ground-truth labels")
    t.exception(
        "11.3",
        SIG,
        "Match the ImageNet label convention to the SigLIP2 evaluator",
        old,
        "A: Set the label file to `val_label.txt` with PyTorch class indices from 0 to 999. "
        "The devkit ground-truth file uses a different mapping.",
        "The fix is a configuration choice between label mappings. The exact file and index convention "
        "are sufficient without a shell command.",
    )


def _parameters(t):
    old = "    --dtype float16 \\\n    --port 8000 \\\n    --max-model-len 64"
    t.pair(
        "P.1",
        SIG,
        "Group the SigLIP2 request length with the model options",
        old,
        "    --dtype float16 \\\n    --max-model-length 64 \\\n    --port 8000",
        "    --dtype float16 \\\n    --max-model-len 64 \\\n    --port 8000",
        "The moved context option has become --max-model-length. The serve parser expects --max-model-len, "
        "so the copied command fails before loading the pooling model. Restore the supported spelling.",
        "Reordering the flags keeps the supported option names and the documented 64-token limit.",
    )
    old = "    --max-model-len 131072 --gpu-memory-utilization 0.8"
    t.pair(
        "P.1.1",
        MUSE,
        "Make the Muse Glimmer memory budget explicit",
        old,
        "    --max-model-len 131072 \\\n    --gpu-memory-utilization 80",
        "    --max-model-len 131072 \\\n    --gpu-memory-utilization 0.80",
        "The CLI expects a fraction between zero and one. Passing 80 for the stated 80 percent exceeds the "
        "valid range and prevents startup. Use 0.8.",
        "The separate option passes the documented 80 percent as a valid fraction and retains the context cap.",
    )
    old = """    --additional-config '{"ascend_compilation_config": {"enable_npugraph_ex": false}}'"""
    compact = old.replace(": ", ":")
    t.pair(
        "P.1.2",
        SIG,
        "Set graph compilation options for SigLIP2 on Atlas 300I Duo",
        old,
        compact.replace("false", "true"),
        compact,
        "The deployment targets 300I Duo, where the 310P backend cannot enable npugraph_ex. This requests "
        "an unsupported compilation path. Keep ascend_compilation_config.enable_npugraph_ex false.",
        "The compact JSON still explicitly disables the unsupported compiler option for 310P.",
    )
    old = "    --tensor-parallel-size 4 --enforce-eager"
    t.pair(
        "P.1.3",
        MUSE,
        "Spell out the text-only Muse Glimmer worker layout",
        old,
        "    --tensor-parallel-size 3 \\\n    --enforce-eager",
        "    --tensor-parallel-size 4 \\\n    --enforce-eager",
        "Three TP ranks cannot evenly split the 32 query heads described above the command. Use TP4 "
        "as in validation or another supported divisor of 32 to avoid an invalid partition.",
        "The four-way split gives eight query heads per rank and preserves the documented KV replication and eager execution.",
    )
    old = "            --enable-auto-tool-choice \\\n            --tool-call-parser qwen3_coder \\\n            --host 0.0.0.0"
    moved = "            --host 0.0.0.0 \\\n            --enable-auto-tool-choice"
    t.pair(
        "P.1.4",
        QWEN,
        "Group automatic tool selection options in the 300I Duo example",
        old,
        moved,
        moved + " \\\n            --tool-call-parser qwen3_coder",
        "The 300I Duo command retains automatic tool choice but drops its required parser. A parser in an "
        "adjacent hardware example does not apply to this process. Pass --tool-call-parser qwen3_coder here.",
        "Both the automatic choice switch and its matching parser remain in the same startup command.",
    )
    old = t.block(SIG, "Required Parameter Descriptions:", "Common Issues Tip:")
    t.pair(
        "P.2",
        SIG,
        "Condense SigLIP2 launch option notes",
        old,
        "Use the settings shown above for SigLIP2.",
        "`--runner pooling` selects embedding inference. `--max-model-len 64` matches the text encoder "
        "limit. Keep `--served-model-name` equal to the model field in embedding requests and "
        "`--limit-mm-per-prompt` at one image per request.",
        "The deployment command is unchanged but both lists of key flag meanings disappear. Explain the "
        "pooling runner and token limit so readers can adapt the example safely.",
        "The revised note explains key options and values. A separate description of every flag is unnecessary.",
        "NIT",
    )
    old = t.block(
        QWEN,
        """        --compilation-config '{"cudagraph_capture_sizes":[4,8,16,32,64,128]""",
        '=== "Atlas 300I Duo"',
    )
    # Distinguish the proposed tiers from the original validation run in the surrounding prose.
    revised = old.replace("On A2 the validated deployment sets", "This A2 example sets")
    revised = revised.replace("[4,8,16,32,64,128]", "[4,8,12,16,32,64,128]")
    t.pair(
        "P.3",
        QWEN,
        "Add a small decode capture tier to the Qwen3.8 A2 example",
        old,
        revised.replace("[4,8,12,16", "[4,6,8,16"),
        revised,
        "The same command sets num_speculative_tokens to 3, so each decode capture size must be divisible "
        "by 4. A tier of 6 cannot match those batches. Use a multiple such as 12 in both the JSON and its note.",
        "All proposed capture tiers, including 12, divide evenly by 3 + 1. The accompanying explanation "
        "describes the example without claiming another hardware validation run.",
    )
    old = '            "kv_role": "kv_consumer",\n            "kv_port": "58080",\n            "engine_id": "7",'
    reordered = '            "engine_id": "7",\n            "kv_role": "kv_consumer",\n            "kv_port": "58080",'
    t.pair(
        "P.4",
        QWEN,
        "Group the A3 Decode engine identity with its Mooncake role",
        old,
        reordered.replace("kv_consumer", "kv_producer"),
        reordered,
        "The A3 Decode script now declares a producer just like the paired Prefill script. No consumer "
        "can pull the cache for the decode stage. Restore kv_consumer on the engine listening at 58080.",
        "The Decode engine remains the consumer with its own ID and KV port. The paired Prefill worker "
        "is the producer and this edit only reorders JSON fields.",
    )


def _syntax(t):
    old = "!!! note\n\n    If deploying a multi-node environment, set up the environment on each node."
    t.pair(
        "X.1",
        DENSE,
        "Clarify the per-node setup reminder for Qwen3",
        old,
        ":::{note}\nRepeat the installation on each node before starting a multi-node service.\n:::",
        "!!! note\n\n    Repeat the installation on each node before starting a multi-node service.",
        "A MyST directive has been inserted in a MkDocs Material tutorial. The directive can appear as "
        "literal text. Use the site's !!! note form and indent the body.",
        "The updated text stays inside a MkDocs admonition and matches the renderer used by this branch.",
    )
    old = '=== "Atlas 800I A3"\n\n    Start the Docker image on each node.'
    t.pair(
        "X.2",
        QWEN,
        "Distinguish A3 container startup in the Qwen3.8 installation tabs",
        old,
        "=== Atlas 800I A3\n\n    Run the container on each A3 node.",
        '=== "Atlas 800I A3"\n\n    Run the container on each A3 node.',
        "Removing the quotes around the A3 label breaks the Material tab declaration and can attach its "
        "commands to the wrong panel. Quote the label after the three equals signs.",
        "The panel has a quoted label and the explanatory text stays four spaces inside the A3 tab.",
    )
    old = "  docker pull quay.io/ascend/vllm-ascend:{{ vllm_ascend_version }}-310p"
    tagged = old.replace("{{ vllm_ascend_version }}", "{tag}")
    t.pair(
        "X.3",
        SIG,
        "Show how to select the 310P image tag for SigLIP2",
        old,
        tagged,
        "  # Replace {tag} with the vLLM Ascend release shown in the IMAGE assignment below.\n" + tagged,
        "The new {tag} is neither a rendered MkDocs variable nor explained as a manual replacement. "
        "A literal copy uses an invalid tag. Explain which release value to substitute or restore the macro.",
        "The comment explains exactly which value to insert. Custom placeholders with replacement guidance are allowed.",
    )
    old = t.block(
        QWEN,
        '!!! note "Atlas 800I A2 HBM requirements"',
        "It is recommended to download",
    )
    note = old.replace("The Atlas 800I A2 examples target", "The A2 commands below assume")
    t.pair(
        "X.4",
        QWEN,
        "Shorten the A2 memory note in the Qwen3.8 prerequisites",
        old,
        note.replace("\n    The A2", "\n  The A2"),
        note,
        "Only two spaces indent the warning. The A2 memory restriction escapes the admonition body. "
        "Indent the paragraph by four spaces beneath the note.",
        "The full hardware caveat remains four spaces inside the titled admonition.",
    )
    old = "  docker ps | grep $NAME"
    fmt = "docker ps --filter name=siglip2-dev --format '{{.Names}} {{.Status}}'"
    t.pair(
        "X.5",
        SIG,
        "Limit SigLIP2 container verification output to name and status",
        old,
        "  " + fmt,
        "  {% raw %}" + fmt + "{% endraw %}",
        "The documentation renderer parses the Docker Go-template fields as Jinja expressions. The leading "
        "dots are invalid Jinja syntax. Wrap the literal format example in a raw block.",
        "The raw delimiters protect the Docker field expressions during rendering and leave the shell command intact.",
    )
    old = "### Container Start Fails with a glibc Version Error {: #docker-runtime-glibc-faq }"
    heading = "### Docker reports a glibc version mismatch"
    t.pair(
        "X.6",
        SIG,
        "Shorten the SigLIP2 container error heading",
        old,
        heading + " {: #glibc-startup-error }",
        heading + " {: #docker-runtime-glibc-faq }",
        "The new heading ID breaks the FAQ introduction's existing #docker-runtime-glibc-faq link. Keep the "
        "stable ASCII ID when changing the visible wording or update each reference.",
        "The question is shorter and the existing ASCII fragment still resolves to the same answer.",
    )


def _structure(t):
    old = "## 8 Performance Evaluation"
    t.pair(
        "S.1",
        SIG,
        "Make the SigLIP2 performance chapter linkable",
        old,
        '**Performance Evaluation** <a id="embedding-performance"></a>',
        old + " {: #8-performance-evaluation }",
        "The performance section becomes a bold line, leaving its benchmark H3s under accuracy evaluation. "
        "Restore the numbered performance H2 to keep all ten top-level chapters.",
        "Adding an explicit ID leaves chapter 8 at H2 with its own benchmark children.",
        "MUST-FIX",
    )
    old = t.block(
        SIG,
        "### 5.2 Multi-Node PD Separation Deployment",
        "## 6 Functional Verification",
    )
    summary = (
        "SigLIP2 only computes embeddings and has no decode stage. Use "
        "[single-node serving](#51-single-node-online-deployment) instead of PD separation."
    )
    t.pair(
        "S.2",
        SIG,
        "Explain the deployment limit for SigLIP2 pooling",
        old,
        summary,
        "### 5.2 Multi-Node PD Separation Deployment\n\n" + summary,
        "Removing the required 5.2 H3 folds the unsupported-mode explanation into 5.1. Retain a distinct "
        "PD section and explain there why pooling has no decode stage.",
        "The required 5.2 heading remains. Its content states the limitation and points to the supported path "
        "without inventing a PD launch.",
        "MUST-FIX",
    )
    old = "## 7 Accuracy Evaluation"
    t.pair(
        "S.3",
        SIG,
        "Add an anchor for the SigLIP2 accuracy chapter",
        old,
        "## VII Accuracy Evaluation {: #7-accuracy-evaluation }",
        old + " {: #7-accuracy-evaluation }",
        "The Roman chapter numeral is inconsistent with the surrounding Arabic numbering. Keep the H2 "
        "and use 7 before Accuracy Evaluation. The chapter itself is present.",
        "The explicit ID preserves the Arabic chapter number, standard title and level of the accuracy section.",
        "NIT",
    )
    old = "### 3.2 ImageNet Labels (Optional, for Accuracy Evaluation)"
    t.exception(
        "S.3",
        SIG,
        "Group the optional SigLIP2 evaluation inputs under prerequisites",
        old,
        "### 3.2 ImageNet validation images and labels (optional)",
        "An additional prerequisite for evaluation data is allowed under chapter 3. Section 3.1 still "
        "documents weights and no interconnect section is needed for the single-node example.",
    )
    old = t.block(SIG, "#### 9.2.1 Model-Specific Optimizations", "## 10 FAQ")
    inline = old.split("#### 9.2.2")[0].split("\n\n", 1)[1].rstrip()
    inline = inline.replace("##### Optimizations Enabled by Default", "**Default settings**")
    inline = inline.replace(
        "##### Optimizations That Require Explicit Enabling",
        "**Explicit tuning options**",
    )
    t.pair(
        "S.4",
        SIG,
        "Flatten the SigLIP2 tuning subsections",
        old,
        "Adjust the server batch size to match the workload.",
        inline,
        "The single sentence replaces both structured alternatives and gives no equivalent guidance. "
        "Restore the default and explicit optimization tables or a feature-combination table with the tuning guide.",
        "Both model-specific tables remain directly under 9.2. Equivalent content is sufficient without separate H4s.",
    )
    old = t.block(MINI, "### 3.2 Verify Multi-node Communication (Optional)", "## 4 Installation")
    t.exception(
        "15.1",
        MINI,
        "Keep the MiniMax-M3 network prerequisite next to the weights",
        old,
        "For a multi-node deployment, check interconnect connectivity before starting the service.",
        "The separate interconnect guide link is optional. Omitting this bonus subsection leaves the required "
        "weight instructions and installation chapter intact.",
    )
    old = t.line(MUSE, "Run prefill and decode on the same node.")
    t.exception(
        "16.1",
        MUSE,
        "Clarify the scope of the Muse Glimmer single-node examples",
        old,
        "The text and multimodal examples run prefill and decode on one node. They use the tensor parallel size",
        "This is an ordinary single-node serving path. No special serving mode is introduced, so it does "
        "not require a new 5.3 subsection.",
    )
    t.exception(
        "navigation",
        "index.md",
        "Help readers choose a model tutorial",
        "This section provides tutorials for different models of vLLM Ascend.",
        "Choose a model to see its deployment steps. For an embedding service, start with "
        "[SigLIP2](SigLIP2.md).",
        "The changed file is the model tutorial navigation page. Its link to a model guide does not make "
        "the index itself subject to the deployment template.",
    )
