"""One review and evaluation interface for paired rules and historical pull requests."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .bundle import Sources, prepare
from .corpus import DATASETS, ROOT, Dataset, dump, load, sync_rules
from .evaluate import compare, evaluate
from .replay import run, select_cases


def parser():
    p = argparse.ArgumentParser(prog="bench", description=__doc__)
    commands = p.add_subparsers(dest="action", required=True)
    for name, help_text in (
        ("list", "List frozen case IDs and domains"),
        ("validate", "Check dataset invariants"),
        ("fetch", "Acquire the selected public Git snapshots"),
        ("prepare", "Write one standalone reviewer input"),
        ("run", "Run a reviewer on selected cases"),
        ("evaluate", "Grade an experiment or third-party result files"),
        ("compare", "Compare reports on the same tasks"),
        ("sync-rules", "Report the review work required by a policy update"),
    ):
        cmd = commands.add_parser(name, help=help_text)
        if name != "compare":
            cmd.add_argument("--dataset", default="vllm-ascend")
        if name in ("list", "prepare", "run", "fetch"):
            cmd.add_argument("suite", choices=["ut", "e2e"])
        if name in ("list", "run", "fetch"):
            cmd.add_argument("--case", dest="ids", action="append")
            cmd.add_argument("--rule")
            cmd.add_argument("--domain")
            cmd.add_argument("--clause")
        if name in ("prepare", "run", "evaluate", "validate", "fetch"):
            cmd.add_argument(
                "--repo", type=Path, help="Git repository containing the historical Ascend commits"
            )
            cmd.add_argument(
                "--upstream", type=Path, help="Git repository containing the matching vLLM commits"
            )
            cmd.add_argument(
                "--fixtures", type=Path, default=ROOT, help="Git repository with the UT case heads"
            )
            cmd.add_argument("--skills", type=Path, help="Git checkout of the pinned doc-quality repository")
        if name in ("run", "prepare", "evaluate", "compare", "sync-rules", "validate"):
            cmd.add_argument("--out", type=Path, required=name in ["prepare", "run", "evaluate"])
        if name == "validate":
            cmd.add_argument("--suite", choices=["ut", "e2e", "all"], default="all")
            cmd.add_argument(
                "--git",
                action="store_true",
                help="Check snapshot and file metadata in the supplied repositories",
            )
            cmd.add_argument(
                "--published", action="store_true", help="Verify UT publication index completeness"
            )
        elif name == "prepare":
            cmd.add_argument("case")
            cmd.add_argument("--round", dest="round_no", type=int, choices=(1, 2), default=1)
        elif name == "run":
            cmd.add_argument("--adapter", required=True, choices=["custom", "ascend", "dsh", "codex"])
            cmd.add_argument("--command", help="Trusted custom reviewer command")
            cmd.add_argument("--model")
            cmd.add_argument("--runtime", type=Path, help="Trusted Ascend engine checkout")
            cmd.add_argument("--mode", choices=["first", "natural", "seeded", "both"], default="first")
        elif name == "evaluate":
            cmd.add_argument("--results", type=Path, required=True)
            cmd.add_argument(
                "--suite", choices=["ut", "e2e"], help="Required for external predictions without run.json"
            )
            cmd.add_argument(
                "--regrade",
                action="store_true",
                help="Apply revised annotations to identical reviewer inputs",
            )
            cmd.add_argument("--human", type=Path, help="Reviewed audit sheet")
            cmd.add_argument("--model-records", type=Path, help="Reuse model.json judgments")
            cmd.add_argument("--judge-command", help="Trusted external semantic judge")
        elif name == "compare":
            cmd.add_argument("left", type=Path)
            cmd.add_argument("right", type=Path)
        elif name == "sync-rules":
            cmd.add_argument("--repo", type=Path, required=True)
            cmd.add_argument("--ref", default="main")
    return p


def main():
    args = parser().parse_args()

    def show(value):
        print(json.dumps(value, ensure_ascii=False, indent=2))

    if args.action == "compare":
        diff = compare(load(args.left), load(args.right))
        if args.out:
            dump(args.out, diff)
        show(diff)
        return
    db = Dataset(DATASETS / args.dataset)
    if args.action == "sync-rules":
        show(sync_rules(db, args.repo, args.ref, args.out))
        return
    if args.action in ("run", "list", "fetch"):
        selected = select_cases(
            db, args.suite, ids=args.ids, rule=args.rule, domain=args.domain, clause=args.clause
        )
        if args.action == "list":
            for case in selected:
                print(
                    case["id"],
                    case.get("rule") or case["domain"],
                    case.get("clause", ""),
                    case["title"],
                    sep="\t",
                )
            return
    sources = Sources(args.repo, args.upstream, args.skills, args.fixtures)
    if args.action == "fetch":
        from .fetch import fetch

        show(fetch(db, args.suite, selected, sources))
    elif args.action == "validate":
        from .validate import validate

        summary = validate(db, args.suite, sources, verify_git=args.git, published=args.published)
        if args.out:
            dump(args.out, summary)
        show({s: {k: v for k, v in obj.items() if k != "coverage"} for s, obj in summary.items()})
    elif args.action == "prepare":
        if args.out.exists():
            sys.exit("Use a new output directory for each snapshot")
        case = db.cases(args.suite)[args.case]
        show(prepare(db, args.suite, case, sources, args.out, round_no=args.round_no))
    elif args.action == "run":
        summary = run(
            db,
            args.suite,
            selected,
            sources,
            args.out,
            adapter=args.adapter,
            model=args.model,
            command=args.command,
            runtime=args.runtime,
            mode=args.mode,
        )
        show(summary)
        if summary["failed"]:
            sys.exit(1)
    elif args.action == "evaluate":
        evaluate(
            db,
            args.results,
            args.out,
            suite=args.suite,
            human=args.human,
            regrade=args.regrade,
            model_records=args.model_records,
            judge=args.judge_command,
            sources=sources,
        )
        print((args.out / "report.md").read_text())


if __name__ == "__main__":
    main()
