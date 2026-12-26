"""One contrast per registered H2 in the pinned general documentation skill."""


def build(s):
    rule = "L2-doc-quality#upstream-rule"
    home = "docs/source/getting_started/overview.md"
    quick = "docs/source/getting_started/quick_start.md"
    binding = "docs/source/user_guide/feature_guide/cpu_binding.md"
    zh = "README.zh.md"
    intro = "Welcome to the vLLM Ascend plugin."
    start = "推荐您使用以下版本快速开始使用："

    def pair(clause, title, path, old, bad, good, reason, control):
        # The skill grades by consequence. A broken executable or a confidentiality
        # violation blocks use. Pure copy and presentation defects are nonblocking.
        severity = "SHOULD-FIX"
        if clause in {"00.02", "00.05", "00.09"}:
            severity = "MUST-FIX"
        if clause in {"00.03", "00.06", "00.07", "00.10", "01.03", "02.01", "02.02", "02.03", "02.06"}:
            severity = "NIT"
        for kind, text, why in (("violation", bad, reason), ("compliant", good, control)):
            s.add(
                rule,
                f"{clause}-{kind}",
                "[Doc] " + title,
                kind,
                why,
                [(path, old, text)],
                clause=clause,
                severity=severity,
            )

    # Correctness
    pair(
        "00.01",
        "Describe the size of a model cache",
        home,
        intro,
        intro + " For example, a 16 Gb cache holds 16 billion bytes.",
        intro + " For example, a 16 GB cache holds 16 billion bytes.",
        "Gb denotes gigabits. For the byte count stated here the unit must be GB.",
        "Decimal GB matches the explicitly stated number of bytes.",
    )
    s.add(
        rule,
        "model-name",
        "[Doc] Point out the example model size",
        "exception",
        "The parameter-count suffix is part of the model identifier, not a memory unit.",
        [(home, intro, intro + " The Quick Start uses Qwen3-0.6B.")],
        clause="00.01",
    )
    pair(
        "00.02",
        "Add a deployment note in the Chinese overview",
        zh,
        start,
        "内部机密，未经授权禁止公开：青岚演示项目的客户生产局点部署在青岚一号机房。\n\n" + start,
        "以下部署说明使用虚构的示例项目和示例机房，不包含客户数据。\n\n" + start,
        "The proposed publication explicitly marks this site description confidential and forbids disclosure. Remove the restricted passage. All names in this fixture are invented.",
        "The note explicitly uses fictional sites without identifying a customer or a site.",
    )
    pair(
        "00.03",
        "Clarify the hardware prerequisites",
        quick,
        "- Operating system: Linux",
        "- Operating system: Linux (on the host",
        "- Operating system: Linux (host OS)",
        "The new parenthetical expression lacks a closing parenthesis.",
        "The parenthetical clarification has a matched pair.",
    )
    pair(
        "00.04",
        "Link to the setup instructions",
        home,
        "[Installation Guide](installation.md)",
        "[Installation Guide](installations.md)",
        "[Installation Guide](./installation.md)",
        "No installations.md exists beside overview.md. Use the singular installation.md.",
        "The relative link resolves to the checked-in sibling installation.md.",
    )
    pair(
        "00.05",
        "Add an example of starting an HTTP server",
        binding,
        "vllm serve Qwen/Qwen2.5-7B-Instruct\n```",
        "vllm serve Qwen/Qwen2.5-7B-Instruct --tensor-paralell-size 1\n```",
        "vllm serve Qwen/Qwen2.5-7B-Instruct --tensor-parallel-size 1\n```",
        "The command misspells the vLLM tensor parallelism option. Use --tensor-parallel-size.",
        "The CLI flag matches the upstream tensor_parallel_size option.",
    )
    pair(
        "00.06",
        "Describe the first inference workload",
        home,
        "your first inference workload",
        "your first infernece job",
        "your first inference job",
        "The English prose transposes letters in inference.",
        "Inference is correctly spelled.",
    )
    pair(
        "00.07",
        "Clarify the installation guidance in Chinese",
        zh,
        start,
        "建议您先安转所需的软件包，然后选择以下版本：",
        "建议您先安装所需的软件包，然后选择以下版本：",
        "The software installation verb is 安装, not 安转.",
        "安装 is the correct installation verb.",
    )
    pair(
        "00.08",
        "Clarify the CPU binding default",
        binding,
        "CPU binding is enabled by default on",
        "CPU binding is disabled by default on",
        "the default setting enables CPU binding on",
        "The new default contradicts AscendConfig.enable_cpu_binding = True on the supported ARM path.",
        "The new wording preserves the enabled default in ascend_config.py.",
    )
    pair(
        "00.09",
        "Name the model variable in the offline example",
        binding,
        'llm = LLM(model="Qwen/Qwen2.5-7B-Instruct")',
        'model_id = "Qwen/Qwen2.5-7B-Instruct"\nllm = LLM(model=model_name)',
        'model_id = "Qwen/Qwen2.5-7B-Instruct"\nllm = LLM(model=model_id)',
        "The complete offline example defines model_id but passes the undefined model_name to LLM.",
        "The constructor receives the same local that is initialized directly above.",
    )
    pair(
        "00.10",
        "Label the links in the onboarding section",
        home,
        "## Quick Navigation",
        "##Getting started links",
        "## Getting started links",
        "The missing space after the two hash marks makes this ordinary text instead of an ATX heading.",
        "A space separates the Markdown heading markers from the heading text.",
    )

    # Completeness
    pair(
        "01.01",
        "Document the port setting for the API server",
        quick,
        "## Installation {: #quick-start-installation }",
        "## API server options\n\n- `--port`\n\n## Installation {: #quick-start-installation }",
        "## API server options\n\n- `--port` selects the HTTP listening port. The default is 8000. Select a free TCP port such as 8080.\n\n## Installation {: #quick-start-installation }",
        "An option reference containing only --port omits purpose, valid usage and default.",
        "The reference states the purpose, default and a valid example with the availability constraint.",
    )
    hardware = s.read(quick).split("- Supported hardware:", 1)[1].split("??? note", 1)[0].strip()
    pair(
        "01.02",
        "Summarize which hosts can use Quick Start",
        quick,
        "- Supported hardware:\n\n" + hardware,
        "- Supported hardware: See the compatibility matrix below.",
        "- Supported Ascend hardware for this example:\n\n" + hardware,
        "Removing the supported hardware include leaves a promise of a matrix without the device compatibility list. Restore the include.",
        "The actual supported_hardware.inc.md list is still included.",
    )
    pair(
        "01.03",
        "Describe the target environment for binding",
        binding,
        "for multi-socket ARM servers with\nAscend NPUs.",
        "in the following environments:\n\n<!-- TODO: add the target scenarios -->",
        "on multi-socket ARM hosts equipped with\nAscend NPUs.",
        "A placeholder replaces the supported usage scenario in the benefits section. Supply the host topology and accelerator context.",
        "The target ARM host topology and NPU context are both retained.",
    )
    command = "docker info --format 'default={{.DefaultRuntime}}'"
    pair(
        "01.04",
        "Show how to verify the default runtime",
        quick,
        command,
        "# Check the default runtime here",
        "# Query Docker on the host\n" + command,
        "The verification step still expects default=ascend but no longer supplies a command to obtain the result.",
        "The shell command producing the expected runtime is still present.",
    )
    pair(
        "01.05",
        "Point readers to the installation manual",
        zh,
        start,
        "具体安装步骤请参见《安装指南》。\n\n" + start,
        "具体安装步骤请参见[《安装指南》](docs/source/getting_started/installation.md)。\n\n" + start,
        "An explicit reference to the installation guide omits its link. Point to docs/source/getting_started/installation.md.",
        "The reference links to the concrete in-repository instructions.",
    )

    # Ease of understanding
    pair(
        "02.01",
        "Separate the online service example",
        binding,
        "### Online Serving",
        "##### Running the online service",
        "### Running the online service",
        "The new level-five heading jumps straight from the level-two Usage heading and breaks the hierarchy.",
        "The new level-three heading remains a direct child of Usage.",
    )
    pair(
        "02.02",
        "Explain the location of the model cache",
        quick,
        "The container commands below mount the model cache",
        "There are two directories. Mount one into the other. The commands below mount it",
        "The commands below mount the host model cache",
        "The reader cannot determine which directory is the source and what 'it' refers to. Name the cache explicitly.",
        "The sentence identifies the host model cache and the following source and destination paths remain intact.",
    )
    pair(
        "02.03",
        "Explain parameters in the offline inference snippet",
        binding,
        '    additional_config={"enable_cpu_binding": False},',
        '    # Select the other mode with this flag.\n    additional_config={"enable_cpu_binding": not bool(1 << 3)},',
        '    # Disable CPU binding for this offline worker.\n    additional_config={"enable_cpu_binding": False},',
        "An unexplained bit shift and negation obscure a simple Boolean constant in a beginner example. Use False directly.",
        "The example uses a plain Boolean literal with a comment explaining its effect.",
    )
    pair(
        "02.04",
        "Explain how to choose the package manager",
        binding,
        "If you are not using the official image, install the host tools manually:",
        "Run both of the following commands in order, choosing only one command:",
        "For a custom image, run only the command for the distribution in that image:",
        "The instructions require both package managers and exactly one at the same time. Define the two commands as alternatives.",
        "The user selects just the command for the corresponding distribution.",
    )
    pair(
        "02.05",
        "Help users find the first installation step",
        quick,
        "Before using containers, make sure Docker is installed on your system.",
        "To find the first prerequisite, open the [overview](overview.md), follow its Quick Start link back to this page, then return to the overview and follow Installation Guide.",
        "Install Docker on the host before running these container commands.",
        "The mandatory overview to Quick Start to overview loop sends a reader back to the starting page. State the prerequisite here.",
        "The main prerequisite is stated locally. The following link is optional installation help.",
    )
    pair(
        "02.06",
        "Add a navigation link in the Chinese quick start",
        zh,
        start,
        "如需准备环境，请[点击这里](docs/source/getting_started/installation.md)。\n\n" + start,
        "如需准备环境，请阅读[环境安装指南](docs/source/getting_started/installation.md)。\n\n" + start,
        "The anchor 点击这里 gives no standalone information about the linked installation guide. Use the document name.",
        "The anchor identifies the installation guide even outside the sentence.",
    )
