"""Incremental review pairs for the English inference feature guides."""


def build(s):
    directory = "docs/source/user_guide/feature_guide/"
    rule = "L2-feature-guide#template-compliance"
    store = "kv_cache_pool_ascend_store.md"
    decoder = "decoder_append_prefill.md"
    ple = "qwen_shared_ple.md"
    lm = "lmcache_deployment.md"
    offload = "moe_expert_offload.md"
    tp = "Fine_grained_TP.md"
    sfa = "mooncake_sfa_v2.md"

    def lines(page, lo, hi=None):
        # Use the pinned base's exact paragraphs, including indentation in tabs and lists.
        return "\n".join(s.read(directory + page).splitlines()[lo - 1 : hi or lo])

    # The evaluator explicitly classifies absent required containers and subsections as F,
    # and insufficient tuning detail as N. Leave unspecified cases at the checklist default.
    severity = {"S.1": "MUST-FIX", "S.2": "MUST-FIX", "10.1": "NIT", "10.2": "NIT"}

    def register(clause, slug, title, kind, why, page, old, new):
        s.add(
            rule,
            slug,
            "[Doc] " + title,
            kind,
            why,
            [(directory + page, old, new)],
            clause=clause,
            severity=severity.get(clause),
        )

    def pair(clause, name, page, old, edit, positive):
        register(clause, name + "-a", edit[0], "violation", edit[2], page, old, edit[1])
        register(clause, name + "-b", positive[0], "compliant", positive[2], page, old, positive[1])

    def exempt(clause, name, title, why, page, old, new):
        register(clause, name, title, "exception", why, page, old, new)

    pair(
        "1.1",
        "pool",
        store,
        lines(store, 5),
        (
            "Shorten the opening description of Ascend Store",
            "KV Cache Pool is an Ascend feature for large language model inference.",
            "The replacement names the feature but removes what is cached and how instances share it. "
            "Identify AscendStoreConnector and the external store in the introduction.",
        ),
        (
            "Introduce cross-instance KV reuse through Ascend Store",
            "KV Cache Pool uses `AscendStoreConnector` to write KV blocks to Mooncake, Memcache or Yuanrong. "
            "Other vLLM instances can then reuse matching prefixes across nodes.",
            "The new introduction identifies the connector, storage backends and cross-instance reuse mechanism.",
        ),
    )

    pair(
        "1.2",
        "benefit",
        decoder,
        lines(decoder, 7),
        (
            "Condense the introduction to follow-up turn routing",
            "The impact of this route varies with request length, cache residency and Decoder load.",
            "The new introduction no longer states the benefit to users. Describe reduced Prefiller "
            "queueing or shorter time to first token for warm follow-ups.",
        ),
        (
            "Explain when Decoder-local routing improves response time",
            "A warm follow-up bypasses the Prefiller queue, so a client can receive its first token sooner. "
            "Mixed prefill and decode work can increase time per output token on a busy Decoder.",
            "A concrete qualitative latency benefit and its tradeoff are enough. No benchmark is necessary.",
        ),
    )

    pair(
        "1.3",
        "release",
        store,
        lines(store, 9),
        (
            "Refresh the Ascend Store release recommendation",
            "Use a recent vLLM-Ascend release for KV pooling.",
            "Removing v0.23.0 loses the feature's introduction boundary. A rolling recommendation cannot "
            "tell a user whether their deployed release includes the feature.",
        ),
        (
            "Clarify the first Ascend Store release",
            "vLLM-Ascend introduced KV Cache Pool in v0.23.0. Use a recent release for the latest fixes.",
            "The historical version remains explicit and distinct from the recommendation to upgrade.",
        ),
    )

    pair(
        "2.1",
        "devices",
        sfa,
        lines(sfa, 20),
        (
            "Simplify the device prerequisite for Mooncake sparse offload",
            "| Hardware | Use an Ascend device with sparse attention support. |",
            "The new hardware row drops the Atlas A3 boundary and the specific 950 exclusion. A device "
            "supporting sparse attention alone may still reject this offload configuration.",
        ),
        (
            "Clarify which Ascend devices support sparse Decode offload",
            "| Hardware | Use Atlas A3. On Ascend 950PR and 950DT, enabling sparse KV offload fails at startup. |",
            "The supported hardware and excluded products are identified by product family.",
        ),
    )

    pair(
        "2.2",
        "host",
        lm,
        lines(lm, 23),
        (
            "Describe the LMCache server connection as a deployment requirement",
            "| Deployment Scenario | The vLLM process must be able to reach the LMCache server. |",
            "Reachability no longer conveys the supported single-host deployment. State that the cache "
            "server and the vLLM process run on the same node.",
        ),
        (
            "Specify the single-host LMCache topology",
            "| Deployment Scenario | Run the LMCache server and all attached vLLM Ascend instances on one host. |",
            "The topology is explicit, including placement of the standalone server relative to every client.",
        ),
    )

    # Engine comparison is conditional on a MindIE product guide. This repository documents vLLM.
    register(
        "2.3",
        "runner",
        "Identify the model runner for shared Qwen PLE",
        "compliant",
        "The row records the relevant vLLM-Ascend runner requirement. No alternate-engine comparison "
        "is required for this product.",
        ple,
        lines(ple, 55),
        "| Engine | Run vLLM-Ascend with Model Runner V2 on every consumer. |",
    )
    exempt(
        "2.3",
        "runner-location",
        "Move the PLE runner prerequisite into the model row",
        "Only MindIE guides require a comparison of supported engines. The V2 requirement is retained "
        "next to the Qwen model restriction, so dropping a standalone Engine row is acceptable.",
        ple,
        lines(ple, 55, 56),
        "| Model | Use Model Runner V2 with Qwen3.8-Flash-Next (`Qwen4ExpForCausalLM` or "
        "`Qwen4ExpForConditionalGeneration`) and a single BF16 PLE layer. |",
    )

    pair(
        "2.4",
        "architecture",
        sfa,
        lines(sfa, 22),
        (
            "Summarize the model requirement for sparse offload",
            "| Model | Use a compatible checkpoint with sparse attention. |",
            "This loses the index_topk requirement and the compress_ratios exclusion that distinguish "
            "supported models. State the actual layout boundary or identify a validated model.",
        ),
        (
            "Identify the sparse model layout that Mooncake V2 accepts",
            "| Model | Use sparse attention with `index_topk`, as in GLM-5.2 W4A8. Models with `compress_ratios` are unsupported. |",
            "Both the architecture constraint and a validated model remain explicit.",
        ),
    )

    pair(
        "2.5",
        "coexistence",
        decoder,
        lines(decoder, 49),
        (
            "Streamline the scheduler compatibility note for Decoder-local prefill",
            "| Feature Mutual Exclusion | Do not combine Decoder-local routing with `dyntra_lb_config.enabled`. "
            "Some other scheduling policies are also incompatible. |",
            "The text still asserts incompatibilities but omits balance scheduling, short-request-first "
            "and the batch job scheduler. Name the conflicting switches and the affected node role.",
        ),
        (
            "Separate Prefill and Decode scheduling restrictions",
            "| Feature Mutual Exclusion | On Decode, disable `dyntra_lb_config.enabled`, `enable_balance_scheduling`, "
            "`short_request_first_config.enabled` and `batch_job_sched_config.enabled`. Prefill can use short-request-first independently. |",
            "The incompatibilities and the independent Prefill exception are stated at their actual scope.",
        ),
    )
    exempt(
        "2.5",
        "coexistence-default",
        "Describe LMCache package discovery in the worker environment",
        "This revision describes a connector import requirement. It introduces no explicit conflict "
        "with another feature, so the absence of a mutual-exclusion row is not itself a defect.",
        lm,
        lines(lm, 25),
        "| Software Dependencies | Install `lmcache` in the Python environment that runs vLLM Ascend so the connector can import it. |",
    )

    pair(
        "2.6",
        "dependencies",
        store,
        lines(store, 38),
        (
            "Shorten the Mooncake backend prerequisites",
            "    | Software Dependencies | Install Mooncake and a compatible glibc. |",
            "This removes both minimum versions from the backend-specific constraint. Restore the Mooncake "
            "and glibc version floors so the reader can evaluate the installed wheel.",
        ),
        (
            "List both Mooncake wheel version requirements",
            "    | Software Dependencies | Install Mooncake 0.3.14.post1 or later on a system with glibc 2.35 or later. |",
            "The software packages and both version thresholds match the original backend requirements.",
        ),
    )

    pair(
        "2.7",
        "network",
        ple,
        lines(ple, 60),
        (
            "Summarize the shared PLE network requirement",
            "| Network | Provide network access for the deployment. |",
            "The network constraint no longer identifies the participants, required trust boundary or "
            "reason. Specify reachability between the owner and all consumers on a trusted fabric.",
        ),
        (
            "Clarify reachability for the shared PLE owner",
            "| Network | Every consumer must reach the owner over a trusted fabric. Control traffic lacks authentication and encryption. |",
            "The operational constraint identifies the endpoints, trust boundary and its reason.",
        ),
    )

    # Move the RFC out of the FAQ so only the new constraints row can satisfy 2.8.
    path = directory + store
    last_row = lines(store, 30)
    faq = lines(store, 1844)
    restriction = "Layerwise transfers cannot reuse a partial final DCP block."
    for key, kind, title, reference, rationale in (
        (
            "dcp-a",
            "violation",
            "Condense the guidance for partial DCP prefix hits",
            "The fine-grained matching RFC describes this restriction.",
            "The new design constraint cites an RFC without a number or link. Link the proposal "
            "covering the unsupported partial final block in the constraints table.",
        ),
        (
            "dcp-b",
            "compliant",
            "Connect the DCP prefix workaround to its design discussion",
            "See [RFC #27253](https://github.com/vllm-project/vllm-ascend/issues/27253).",
            "The constraints table describes the unsupported case and links the numbered proposal.",
        ),
    ):
        row = f"| Design Constraints | {restriction} {reference} |"
        s.add(
            rule,
            key,
            "[Doc] " + title,
            kind,
            rationale,
            [(path, last_row, last_row + "\n" + row), (path, faq, faq.split(" See ")[0])],
            clause="2.8",
        )

    exempt(
        "2.8",
        "standalone",
        "Clarify how the standalone LMCache server shares a host",
        "This operational placement note introduces no RFC-dependent design constraint. A separate "
        "solution-constraints row is unnecessary.",
        lm,
        lines(lm, 23),
        "| Deployment Scenario | Place `lmcache server` on the same node as the vLLM Ascend instances that use it. |",
    )

    pair(
        "3.1",
        "transport",
        ple,
        lines(ple, 42, 46),
        (
            "Summarize the available shared-table transports",
            "The available backends are `a2`, `a3` and `a5`. They use either HIXL or MemFabric BM.",
            "Listing choices loses the hardware and fabric criteria for selecting a backend. Map each "
            "scenario to the corresponding transport in Usage Scenarios.",
        ),
        (
            "Organize PLE deployment choices by network fabric",
            "| Deployment environment | Backend | Transport |\n|---|---|---|\n"
            "| A2 with device RoCE | `a2` | HIXL RoCE |\n"
            "| A3 supernode with BM host memory | `a3` | MemFabric BM |\n"
            "| A5 with UB resources | `a5` | HIXL UB |",
            "Each hardware and fabric combination has one clearly identified backend and transport.",
        ),
    )

    pair(
        "3.2",
        "limits",
        decoder,
        lines(decoder, 38),
        (
            "Shorten the Decoder-local routing workload guidance",
            "Evaluate other workloads against your own deployment goals.",
            "This removes the stated boundary for stateless, single-turn and Decode-bound traffic. "
            "List workloads where the expected reuse or latency benefit is absent.",
        ),
        (
            "Explain when to keep append-prefill disabled",
            "Keep append-prefill disabled for single-turn requests, clients without `X-Session-ID`, "
            "sessions that outlive KV retention, or Decode-bound deployments with a tight TPOT budget.",
            "The preceding positive workload description is now paired with explicit negative selection criteria.",
        ),
    )

    step = lines(lm, 36, 41)
    pair(
        "4.1",
        "sequence",
        lm,
        step,
        (
            "Condense the first step of LMCache deployment",
            "1. Start the cache service with a host-memory budget and an eviction policy.",
            "The first numbered step has lost its launch command. Restore the fenced lmcache server "
            "invocation before the second step starts the vLLM instance.",
        ),
        (
            "Make the first LMCache launch step easier to follow",
            "1. Start the standalone cache process in the first terminal.\n\n"
            "    ```bash\n    lmcache server --chunk-size 128 --l1-size-gb 50 --eviction-policy LRU\n    ```",
            "Each numbered step still includes its own command, and the service order remains explicit.",
        ),
    )

    cwd = lines(decoder, 121, 125)
    pair(
        "4.2",
        "directory",
        decoder,
        cwd,
        (
            "Simplify the append-prefill proxy launch sequence",
            "Start the proxy in a separate shell.\n\n```bash\n" + lines(decoder, 125),
            "The script path is relative to the repository root. Removing both the cd step and working "
            "directory instruction leaves the relative launch unresolved in a fresh shell.",
        ),
        (
            "Specify the starting directory for the append-prefill proxy",
            "In a new shell, change to your local vLLM Ascend checkout before launching the proxy.\n\n"
            "```bash\ncd /path/to/vllm-ascend\n" + lines(decoder, 125),
            "The command and the explanation establish the working directory before using the relative script path.",
        ),
    )

    pair(
        "4.3",
        "flags",
        offload,
        lines(offload, 78, 80),
        (
            "Summarize server options in the expert offload example",
            "The example uses graph replay, a context length of 131072 and prefix caching.",
            "The replacement lists settings but removes their effects. Explain the graph slot bound, "
            "the per-request context budget and the reason for enabling prefix reuse below the command.",
        ),
        (
            "Explain the main limits in the expert offload launch example",
            "- `--compilation-config` disables compilation and limits graph replay to decode. "
            "Two requests with five draft tokens each need 72 slots at `top_k=6`, within the 84 configured.\n"
            "- `--max-model-len 131072` caps the combined prompt and output length of each request.\n"
            "- `--enable-prefix-caching` reuses matching KV blocks to reduce repeated prefill work.",
            "Readers can connect command arguments to graph feasibility, context size and cache behavior.",
        ),
    )

    pair(
        "4.4",
        "startup",
        decoder,
        lines(decoder, 135),
        (
            "Shorten the append-prefill proxy startup check",
            "Wait until the proxy finishes starting.",
            "The guide removes the only concrete startup indicator for this step. Quote the expected "
            "one-Prefill, one-Decode initialization message so users can distinguish readiness from a stall.",
        ),
        (
            "Show the startup message for a one-Prefill, one-Decode proxy",
            "When both backends are registered, the proxy logs `Initialized 1 prefill clients and 1 decode clients in worker <pid>.`",
            "An exact message with a variable worker PID gives users an observable deployment milestone.",
        ),
    )

    a2_a5 = lines(ple, 99, 121)
    pair(
        "4.5",
        "backends",
        ple,
        a2_a5,
        (
            "Group HIXL deployment commands in the PLE guide",
            a2_a5.replace("#### A2 HIXL", "#### HIXL deployments").replace(
                "#### A5 HIXL UB", "For A5, use UB."
            ),
            "A2 RoCE and A5 UB require different owner and consumer options. Combining them under one "
            "subheading makes it hard to tell which command pair applies. Give each its own subsection.",
        ),
        (
            "Name the HIXL transport in each PLE deployment heading",
            a2_a5.replace("#### A2 HIXL", "#### A2 with HIXL RoCE").replace(
                "#### A5 HIXL UB", "#### A5 with HIXL UB"
            ),
            "A2 and A5 retain independent subsections, each identifying the device and the corresponding transport.",
        ),
    )
    exempt(
        "4.5",
        "single-host",
        "Describe the two terminals in the LMCache example",
        "Two terminals implement one single-host scenario. They are sequential steps, so they do "
        "not require separate scenario subheadings.",
        lm,
        lines(lm, 36),
        "1. In the first of two terminals on the same host, start the LMCache server.",
    )

    config = lines(store, 157, 170)
    pair(
        "4.6",
        "json",
        store,
        config,
        (
            "Shorten the Mooncake JSON example for operators",
            "    Set `protocol` to `ascend` and `master_server_address` to the address of your Mooncake Master.",
            "The named mooncake.json file now has only individual field hints. Provide a complete minimal "
            "JSON block that can be saved after substituting the deployment address.",
        ),
        (
            "Group connection settings in the Mooncake JSON example",
            config.replace(lines(store, 159, 162), "\n".join(lines(store, n) for n in (162, 159, 160, 161))),
            "The fenced example remains a complete JSON object. Moving the master address next to the "
            "connection settings preserves every required field and valid JSON syntax.",
        ),
    )
    exempt(
        "4.6",
        "cli",
        "Clarify the standalone cache server command",
        "This server step configures its cache entirely through CLI options. No separate JSON file "
        "is needed for the server, and the vLLM connector example elsewhere is unchanged.",
        lm,
        lines(lm, 36),
        "1. Start the LMCache process with its cache size and eviction policy on the command line.",
    )

    pair(
        "5.1",
        "verify",
        sfa,
        lines(sfa, 88, 92),
        (
            "Describe where to look for sparse KV transfer status",
            "Send a request through the proxy and inspect the Decode logs for transfer activity.",
            "Removing the grep command leaves no executable check or precise log search phrase. Provide "
            "a command against the Decode log that locates the transfer timing record.",
        ),
        (
            "Show how to locate recent Mooncake receive records",
            "After a proxy request completes, inspect the latest transfer on Decode.\n\n"
            '```bash\ngrep -F "Staged DSA PD mooncake receive timing:" /path/to/decode.log | tail -n 1\n```',
            "The literal search command identifies the relevant event, and the next paragraph describes its fields.",
        ),
    )

    pair(
        "5.2",
        "hit",
        lm,
        lines(lm, 72, 76),
        (
            "Simplify the LMCache verification procedure",
            "2. Review the vLLM log after the second request and confirm caching works.",
            "No observable condition remains to distinguish a real external cache hit. Give the statistic "
            "and its expected nonzero value after the repeated prompt.",
        ),
        (
            "Identify a successful external prefix-cache hit",
            "2. After the second request, look for `External prefix cache hit rate` in the periodic vLLM "
            "statistics. A value above zero confirms reuse by LMCache.",
            "The exact log field and threshold are sufficient. A particular example percentage is optional.",
        ),
    )

    table = lines(offload, 132, 137)
    no_required = "\n".join("|".join(row.split("|")[:4] + row.split("|")[5:]) for row in table.splitlines())
    pair(
        "6.1",
        "table",
        offload,
        table,
        (
            "Streamline the expert offload parameter table",
            no_required,
            "The reduced table drops the Required column, so readers cannot tell which settings are "
            "conditional. Restore the requiredness of each parameter alongside type, default, range and description.",
        ),
        (
            "Clarify the required settings for expert offload",
            table.replace("Yes for offload", "Yes to enable offload").replace(
                "When enabled", "When `enabled=true`"
            ),
            "All six columns remain aligned, and the requiredness of the resident expert count is explicit.",
        ),
    )

    pair(
        "6.2",
        "dependencies-pool",
        offload,
        lines(offload, 139, 141),
        (
            "Summarize native and pooled DSpark routing defaults",
            "The default configuration uses native routing. The optional pool adjusts expert selection.",
            "The two Pool only rows no longer say that protected_positions and suffix_experts must be "
            "provided together. Restore the dependency, including the valid zero value.",
        ),
        (
            "Explain how the two DSpark pool settings work together",
            "Provide `protected_positions` and `suffix_experts` together to enable the pool. "
            "Setting `suffix_experts=0` still selects pooled routing. Omit both fields or set both to `null` for native routing.",
            "The activation rule distinguishes zero from absence and identifies the exact coupled fields.",
        ),
    )
    exempt(
        "6.2",
        "independent",
        "Clarify the LMCache chunk-size unit",
        "The edited chunk size is an independent server option. Its row requires no new dependency "
        "note. The existing L1 size and eviction policy dependency remains documented.",
        lm,
        lines(lm, 84),
        lines(lm, 84).replace(
            "Minimum number of tokens in a KV cache chunk", "Minimum KV chunk length in tokens"
        ),
    )

    pair(
        "6.3",
        "parameter",
        offload,
        lines(offload, 135),
        (
            "Simplify the resident expert option name in the reference",
            lines(offload, 135).replace("num_device_experts", "device_experts"),
            "The renamed table key device_experts does not match num_device_experts in the launch JSON "
            "or the typed config. Use the literal option name so readers can copy it.",
        ),
        (
            "Clarify what num_device_experts controls",
            lines(offload, 135).replace(
                "Resident NPU slots per routed layer.",
                "Number of expert slots kept on the NPU in each routed layer.",
            ),
            "The table and the sample still name num_device_experts consistently. Only its explanation changes.",
        ),
    )

    pair(
        "S.1",
        "containers",
        lm,
        "## Configuration Parameters",
        (
            "Keep LMCache settings next to the deployment steps",
            "**Configuration parameters**",
            "A bold label leaves the parameter table inside the verification subsection. Restore a "
            "separate Configuration Parameters H2. The presence of the table alone is insufficient.",
        ),
        (
            "Introduce the LMCache settings table by configuration owner",
            "## Configuration Parameters\n\nPass connector fields to vLLM and cache sizing options to `lmcache server`.",
            "The three required second-level sections remain separate. The added text explains how to read the table.",
        ),
    )

    pair(
        "S.2",
        "subsections",
        lm,
        "### Verifying the Feature",
        (
            "Continue from the LMCache launch directly into cache checks",
            "**Check cache reuse after startup**",
            "The validation commands remain, but a bold line merges them into the launch example. "
            "Restore a distinct verification H3 under Feature Usage.",
        ),
        (
            "Introduce the LMCache verification sequence",
            "### Verifying the Feature\n\nUse the running instance to test reuse across two requests.",
            "Usage Scenarios, Constraints and Limitations, Usage Example and Verifying the Feature "
            "remain navigable H3 sections. The added lead-in changes no section boundaries.",
        ),
    )

    pair(
        "S.3",
        "levels",
        offload,
        "### Constraints and Limitations",
        (
            "Promote expert offload constraints in the guide outline",
            "## Constraints and Limitations",
            "The constraints are now a sibling of Feature Introduction rather than its H3 child. "
            "Keep this heading at level three in a required container.",
        ),
        (
            "Introduce the expert offload deployment constraints",
            "### Constraints and Limitations\n\nCheck the target model and deployment topology before loading the weights.",
            "One H1 and the standard H2 hierarchy remain intact. The constraints are still nested under Feature Introduction.",
        ),
    )
    move_from = lines(lm, 11, 29)
    exempt(
        "S.3",
        "usage-placement",
        "Place LMCache workload guidance next to deployment",
        "Usage Scenarios can live under Feature Usage. The same H3 and workload table remain present "
        "between the usage heading and the preparation steps. Constraints stay under Feature Introduction.",
        lm,
        move_from,
        lines(lm, 18, 27) + "\n\n" + lines(lm, 11, 16) + "\n\n" + lines(lm, 29),
    )

    # Optional sections are reviewed only when their contents change. Omitting the
    # entire section does not create a mandatory-section finding.
    pair(
        "8.1",
        "diagram",
        ple,
        lines(ple, 20, 33),
        (
            "Condense the shared PLE execution overview",
            "An owner serves the rows selected by each consumer over MemFabric BM or HIXL.",
            "The edited Working Principle retains numbered steps but loses the end-to-end diagram. "
            "Restore the owner, transport and consumer flow for the complete optional explanation.",
        ),
        (
            "Simplify the shared PLE data-flow diagram",
            "```text\nCheckpoint -> Owner -> Shared BF16 table\n"
            "                            |\n"
            "                   BM (A3) or HIXL (A2/A5)\n"
            "                            |\n"
            "                            v\n"
            "                 Selected rows -> Consumer lookup\n```",
            "The simpler text diagram still covers the checkpoint, owner, transport split and consumer "
            "lookup. The numbered explanation immediately below remains in place.",
        ),
    )

    steps = lines(ple, 35, 38)
    pair(
        "8.2",
        "workflow",
        ple,
        steps,
        (
            "Present PLE row lookup as a narrative below the diagram",
            "The owner loads the checkpoint and publishes the table. Consumers attach once, request "
            "selected rows and use the returned BF16 values for their local lookup.",
            "The revised paragraph removes the step numbering below an existing multi-component diagram. "
            "Retain an ordered explanation of publication, attachment, fetch and lookup.",
        ),
        (
            "Clarify the four stages of shared PLE lookup",
            "1. The owner reads the checkpoint metadata and publishes the immutable table.\n"
            "2. Consumers attach and record the table identity and generation.\n"
            "3. Each lookup sends row IDs and receives only the selected rows.\n"
            "4. The consumer prepares a local BF16 result and continues inference.",
            "Each phase of the diagram is explained in execution order with a numbered step.",
        ),
    )

    field_intro = "### Working Principle"
    metadata = (
        "The proxy reports both the original and final routing decision in `proxy_metrics`. "
        "Read them together when checking a cache miss."
    )
    pair(
        "8.3",
        "metadata",
        decoder,
        field_intro,
        (
            "Describe route metadata in the append-prefill execution flow",
            field_intro + "\n\n" + metadata,
            "The new interface description introduces two route decisions but omits the field mapping. "
            "Add a small field table identifying initial_route and final_route so operators can distinguish a retry.",
        ),
        (
            "Map the proxy response fields to the routing sequence",
            field_intro + "\n\n" + metadata + "\n\n| Field | Meaning |\n|---|---|\n"
            "| `initial_route` | Route selected for the first attempt. |\n"
            "| `final_route` | Route that served the response after any fallback. |",
            "The added metadata explanation maps both field names to their meanings, including the effect of fallback.",
        ),
    )
    exempt(
        "8.3",
        "no-interface",
        "Explain expert cache misses during decode",
        "This description covers data movement between CPU and NPU without introducing a response "
        "schema or internal metadata fields, so no interface table is needed.",
        offload,
        lines(offload, 13),
        "- **Decode** checks for each selected expert in the NPU cache and copies only missing expert weights from host memory.",
    )

    pair(
        "9.1",
        "prerequisites",
        lm,
        lines(lm, 31, 32),
        (
            "Condense environment setup for the LMCache sample",
            "- Start the vLLM Ascend container from the [Installation Guide](../../getting_started/installation.md).",
            "Starting the container alone omits installation of LMCache in the same Python environment. "
            "Restore that prerequisite before the example invokes lmcache server.",
        ),
        (
            "Separate container setup and connector installation for LMCache",
            "1. Start a container using the [Installation Guide](../../getting_started/installation.md).\n"
            "2. In the container, install LMCache into the Python environment used by vLLM Ascend.",
            "Both required preparation steps are present in order and the installation cross-reference is retained.",
        ),
    )

    pair(
        "9.2",
        "preparation-link",
        sfa,
        lines(sfa, 33, 34),
        (
            "Shorten the Mooncake preparation reference",
            "- Follow the Mooncake PD deployment guide to configure transfer dependencies and networking.",
            "This edited prerequisite names a separate deployment guide but removes its working link. "
            "Link the named resource so readers can reach the network and dependency setup.",
        ),
        (
            "Link the Mooncake network setup from sparse offload prerequisites",
            "- Complete the [Mooncake PD setup](../../tutorials/features/pd_disaggregation_mooncake_single_node.md) "
            "for both nodes, including transfer dependencies and networking.",
            "The cross-reference resolves to the existing single-node P/D tutorial and identifies the "
            "preparation steps relevant to sparse offload.",
        ),
    )

    tuning = lines(offload, 151, 158)
    pair(
        "10.1",
        "tuning",
        offload,
        tuning,
        (
            "Summarize expert offload slot tuning",
            "3. Adjust `num_device_experts` to suit your deployment and repeat the benchmark.",
            "The revised tuning section removes separate actions for KV pressure and higher concurrency. "
            "Give concrete recommendations for each workload goal instead of asking readers to experiment blindly.",
        ),
        (
            "Organize expert slot tuning by workload goal",
            "| Goal | Recommended adjustment |\n|---|---|\n"
            "| Preserve KV capacity | Lower `num_device_experts` and restart if resident experts leave too little KV memory. |\n"
            "| Reduce decode stalls | At the target concurrency, raise the slot count in small increments and compare TPOT on fixed requests. |\n"
            "| Fit the host copy | Budget RAM for every expert. Changing NPU slots does not shrink that copy. |",
            "The table ties each operational goal to a distinct intervention and keeps the host-memory caveat.",
        ),
    )

    sizing = lines(ple, 185, 187)
    pair(
        "10.2",
        "tradeoff",
        ple,
        sizing,
        (
            "Shorten the HIXL capacity tuning example",
            "The validated A2 deployment uses `capacity=131072`. Keep the value below 262144.",
            "The new text no longer relates capacity to token count and local PLE heads, or explains "
            "the host-memory cost. Restore those relationships so the example is adaptable.",
        ),
        (
            "Explain how HIXL capacity changes with the lookup batch",
            "Multiply peak lookup tokens by PLE heads per rank to size `capacity`. Keep it below 262144. "
            "The validated 4096-token A2 setup needs 131072 rows and exceeds the 65536 default.\n\n"
            "Each consumer worker registers a receive buffer. Increasing the row limit consumes more pinned host memory on the owner.",
            "The reader can derive a row limit from batch size and head count and account for the staging-memory tradeoff.",
        ),
    )

    pair(
        "10.3",
        "measurements",
        tp,
        lines(tp, 344),
        (
            "Condense the setup for fine-grained TP measurements",
            "We measured DeepSeek-R1-W8A8 on a disaggregated Decode deployment with DP32, EP32 and fine-grained TP size 8.",
            "The following table still reports TPOT and per-card memory measurements but the revised "
            "setup loses the Atlas A2 hardware model. Keep the product family with the results.",
        ),
        (
            "Identify the hardware and topology used for fine-grained TP results",
            "We measured DeepSeek-R1-W8A8 on 32 Atlas A2 cards with 64 GB each. The disaggregated Decode "
            "instance used DP32, EP32 and fine-grained TP size 8.",
            "The measured results remain tied to a named accelerator, per-card memory, model and parallel topology.",
        ),
    )
    exempt(
        "10.3",
        "estimate",
        "Show the memory arithmetic behind expert slot sizing",
        "The example is explicitly hypothetical capacity arithmetic. It reports no measured "
        "performance, so it needs no benchmark hardware attribution.",
        offload,
        lines(offload, 160, 164),
        "For a sizing estimate, assume 48 offloaded layers and 8 MiB per expert including scales and padding. "
        "Four extra slots add `4 × 48 × 8 MiB = 1536 MiB` of resident weights. The two shared buffers stay the same size.",
    )

    faq_intro = lines(store, 1731, 1733)
    pair(
        "11.1",
        "faq",
        store,
        faq_intro,
        (
            "Focus the cache pool FAQ on backend diagnostics",
            lines(store, 1731) + "\n\nThe questions below cover issues specific to the cache pool.",
            "This edit removes the opening link to the project's general FAQ. The backend diagnostics "
            "guide and external vendor FAQs do not replace the shared installation and environment reference.",
        ),
        (
            "Route general installation questions to the project FAQ",
            "For installation and environment issues, start with the [public FAQ](../../faqs.md).\n\n"
            + lines(store, 1731),
            "The shared FAQ is linked at the start, followed by the more specialized backend diagnostic reference.",
        ),
    )

    pair(
        "11.2",
        "faq-cause",
        tp,
        lines(tp, 370),
        (
            "Condense the explanation for missing TP options at startup",
            "The startup log may omit the affected options.",
            "The edited FAQ repeats the symptom and drops the cause. Explain that an insufficient "
            "graph-capture bound disables these knobs so the following resolution makes sense.",
        ),
        (
            "Explain why the startup summary can omit projection TP",
            "The runtime disables these options when the largest graph capture size cannot cover a decode step. "
            "The startup warning identifies the affected options.",
            "The entry preserves the observable symptom, its specific cause and the existing corrective steps. "
            "Separate bold labels for all three are unnecessary.",
        ),
    )

    command = lines(store, 1830, 1834)
    pair(
        "11.3",
        "faq-command",
        store,
        command,
        (
            "Simplify the restart instructions for layerwise graph capture",
            "1. Turn on breakable CUDA graphs in every instance's launch environment before restarting the service.",
            "The resolution now describes an action but removes the executable export and value. "
            "Provide the exact shell command for each instance before the restart check.",
        ),
        (
            "Show where to set the breakable graph option for the next launch",
            "1. Run this command in the launch shell for each mixed instance before starting vLLM.\n\n"
            "    ```bash\n    export VLLM_USE_BREAKABLE_CUDAGRAPH=1\n    ```",
            "The resolution gives the runnable command with its value and timing, and the subsequent "
            "step still explains how to confirm recovery.",
        ),
    )

    exempt(
        "navigation",
        "guide-index",
        "Link the LMCache deployment guide from the feature index",
        "This index only adds a navigation link. It is outside the feature-guide content template "
        "even though its file lives in the same directory.",
        "index.md",
        lines("index.md", 3),
        "Browse deployment and configuration guides for vLLM Ascend features.\n\n- [Deploy LMCache](lmcache_deployment.md)",
    )

    exempt(
        "8.1",
        "intro-only",
        "Describe cache ownership in the LMCache introduction",
        "The guide describes a simple host-memory handoff in its introduction. No separate Working "
        "Principle subsection has been introduced, so the optional diagram requirement is inactive.",
        lm,
        lines(lm, 7),
        lines(lm, 7) + " The standalone server owns the host cache even when multiple vLLM processes use it.",
    )

    exempt(
        "9.1",
        "launch-flag",
        "Describe how to apply embedding TP to a standalone deployment",
        "For an existing TP and EP deployment the example uses a direct launch option. It does not "
        "introduce external services, installation steps or an environment preparation requirement.",
        tp,
        lines(tp, 135),
        lines(tp, 135) + "\n\nFor an existing DP4 and TP4 deployment, add the "
        "`finegrained_tp_config` object below to the server's `--additional-config` argument.",
    )

    structured = "structured_output.md"
    exempt(
        "9.2",
        "request-option",
        "Clarify how to request structured output on Ascend",
        "A client can pass the structured output option on a request to an existing server. No "
        "environment preparation step or link to such a step is needed.",
        structured,
        lines(structured, 17),
        "Use the same structured output request options with a running vLLM Ascend server as with upstream vLLM.",
    )

    exempt(
        "10.1",
        "schema",
        "Explain how schema choices affect structured output",
        "The example describes a format requirement determined by the client. It adds no tunable "
        "server settings or performance claims that call for a scenario-specific tuning section.",
        structured,
        lines(structured, 9),
        "Choose a schema that matches the response your client expects. For example, require a string "
        "field called `city` in a JSON object while leaving the city name up to the model.",
    )

    exempt(
        "11.1",
        "reference",
        "Direct LMCache users to the full command reference",
        "A link to local command help at the end of the parameter table is still reference material. "
        "It introduces no FAQ section and does not require a link to the project's public FAQ.",
        lm,
        lines(lm, 88),
        "Run `lmcache server --help` inside the container to list all server options "
        "available in your installed version of LMCache.",
    )
