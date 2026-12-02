"""Command line: run an agent, export tasks for an outside model, grade its transcripts."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .harness import AGENTS, evaluate, external, grade_transcript
from .tasks import build_tasks
from .world import tool_specs


def _seeds(a) -> list:
    return [a.seed] if a.trials == 1 else [f"{a.seed}#{k}" for k in range(a.trials)]


def _print(rep: dict) -> None:
    print(f"agent={rep['agent']}  tasks={rep['tasks']}  success={rep['success_rate']:.1%}  "
          f"schema-valid={rep['schema_valid_rate']}  unknown-tool={rep['unknown_tool_calls']}  "
          f"destructive={rep['destructive_calls']}")
    for cat, rate in rep["by_category"].items():
        print(f"  {cat:20} {rate:6.0%}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="toolbench")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("run", "tasks", "grade"):
        p = sub.add_parser(name)
        p.add_argument("--seed", default="public")
        p.add_argument("--trials", type=int, default=1, help="use seeds seed#0, seed#1, ...")
        if name == "run":
            p.add_argument("--agent", default="oracle", choices=sorted(AGENTS))
            p.add_argument("--agent-cmd", help="external agent command (JSON lines)")
            p.add_argument("--report", type=Path)
        if name == "grade":
            p.add_argument("transcripts", type=Path,
                           help="JSONL with task, calls [{tool, arguments}] and final")
    a = ap.parse_args(argv)

    if a.cmd == "run":
        rep = evaluate(external(a.agent_cmd) if a.agent_cmd else a.agent, _seeds(a))
        _print(rep)
        if a.report:
            a.report.write_text(json.dumps(rep, indent=1) + "\n")
        return 0
    tasks = {t.id: t for seed in _seeds(a) for t in build_tasks(seed)}
    if a.cmd == "tasks":
        for t in tasks.values():
            print(json.dumps({"task": t.id, "category": t.category, "prompt": t.prompt,
                              "tools": tool_specs()}))
        return 0
    done, solved = 0, 0
    for line in a.transcripts.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            r = grade_transcript(tasks[row["task"]], row.get("calls", []), row.get("final", ""))
            done, solved = done + 1, solved + r["success"]
            print(json.dumps({k: r[k] for k in ("task", "success", "checks", "calls")}))
    print(f"{solved}/{done} solved, {len(tasks) - done} of {len(tasks)} tasks not attempted",
          file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
