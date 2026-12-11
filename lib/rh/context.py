"""What the harness tells a session or a subagent at its start: rules, paths, state, tools.

Used by hooks/digest.py (SessionStart) and hooks/subagent_context.py (SubagentStart).
Python 3.9 compatible; no third-party imports.
"""
from __future__ import annotations

import os
import pathlib
import re
import shutil
import subprocess

from .config import Config

ID_RE = re.compile(r"^[A-Za-z]{1,4}-?\d+[a-z]?$")
CLOSED = ("settled", "parked", "done", "closed", "abandoned")
BIN = pathlib.Path(__file__).resolve().parents[2] / "bin"


def git(root, *args: str, timeout: float = 5) -> str:
    try:
        r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=timeout)
        return r.stdout if r.returncode == 0 else ""
    except Exception:
        return ""


def queue_rows(cfg: Config, n: int, include_closed: bool = False) -> "list[str]":
    """The first n open problems of the queue: `  ID (status [owner]) text`."""
    path = cfg.path("queue")
    rows: "list[str]" = []
    try:
        with open(path) as f:
            for line in f:
                cells = [c.strip() for c in line.strip().strip("|").split("|")]
                if len(cells) < 3 or not ID_RE.match(cells[0]):
                    continue
                status = cells[2]
                owner = cells[3] if len(cells) > 3 else ""
                if not include_closed and status.split(" ")[0].lower().strip("*") in CLOSED:
                    continue
                text = re.sub(r"\s+", " ", cells[1])
                text = text if len(text) <= 88 else text[:85] + "..."
                who = "" if owner in ("", "—", "-") else f" [{owner[:40]}]"
                rows.append(f"  {cells[0]} ({status[:40]}{who}) {text}")
    except OSError:
        return [f"  ({cfg.rel(path)} not found)"]
    return rows[:n]


def ledger_recent(cfg: Config, n: int) -> "list[str]":
    """The last n table rows added to the ledger: uncommitted additions first, then by commit."""
    top = cfg.git_toplevel()
    path = cfg.path("ledger")
    if not top or not path:
        return []
    rel = os.path.relpath(path, top)
    rows: "list[str]" = []
    for out in (git(top, "diff", "HEAD", "--unified=0", "--", rel),
                git(top, "log", "-p", "-n", "15", "--format=", "--unified=0", "--", rel)):
        for line in out.splitlines():
            if line.startswith("+|") and not re.match(r"^\+\|[\s|:-]+$", line):
                cells = [c.strip() for c in line[1:].strip().strip("|").split("|")]
                if cells and cells[0].lower() not in ("claim", "finding", "id", "result", "#"):
                    rows.append(" | ".join(cells[:2]))
            if len(rows) >= n:
                break
        if len(rows) >= n:
            break
    return [f"  {r[:118] + ('...' if len(r) > 118 else '')}" for r in rows[:n]]


def paths_block(cfg: Config) -> "list[str]":
    """Where things are, relative to the research root R."""
    s = cfg.data["state"]
    out = [f"R = {cfg.root}" + (f" (project: {cfg.project['name']})" if cfg.project["name"] else ""),
           f"  problems: R/{s['queue']}   attempts (append-only, one entry per approach, failures included): "
           f"R/{s['attempts']}",
           f"  claims and their evidence: R/{s['ledger']}   reproduction: R/{s['reproduce']}   "
           f"per-problem folders: R/{s['problems']}/q-<ID>/",
           f"  literature library: R/{cfg.data['literature']['library']}/"]
    if cfg.lean["project"]:
        out.append(f"  Lean project: R/{cfg.lean['project']} (library {cfg.lean_library()}); work from there or "
                   "through `lake env`; never `lake clean` or a whole-project build while others work")
    if cfg.papers:
        out.append("  papers: " + ", ".join(f"{k} = R/{v['dir']}" for k, v in cfg.papers.items()))
    return out


def tools_line(cfg: Config) -> str:
    """The harness's command-line tools that apply to this project (they are on the Bash PATH)."""
    tools = ["semsearch (local meaning-based search of all research text; also MCP tool semsearch)",
             "litsearch (arXiv/OpenAlex/Semantic Scholar; generic terms only)"]
    if cfg.lean["project"]:
        tools.insert(0, "lean-check FILE (compile + axiom audit; --frozen REF)")
        tools.append("lean-lsp (Lean language server from the shell)")
    if cfg.papers:
        tools.append("paper-check DIR (LaTeX build + lint)")
        tools.append("claimgraph deps|impact|check (what rests on what across papers, Lean and the ledger)")
    if cfg.compute["aws_profile"]:
        tools.append(f"rjob (AWS batch jobs, profile {cfg.compute['aws_profile']}; spend logged)")
    tools.append("research-loop (unattended researcher + referee runs over the queue)")
    where = f" in {BIN}" if not shutil.which("semsearch") else ""
    return "Tools" + where + ": " + "; ".join(tools) + ". Agents: research:researcher, research:referee, " \
        "research:lean-prover, research:lit-scout."


def digest(cfg: Config, source: str, branch: str, max_lines: int = 40) -> str:
    out = [f"## Research context (session digest: {source}; branch {branch or '?'})",
           "Hard rules (the research guard hook blocks some violations; repeat them in every brief):"]
    out += [f"- {r}" for r in cfg.describe_rules()]
    out.append("Where things are:")
    out += paths_block(cfg)
    out.append(f"Open problems (R/{cfg.data['state']['queue']}, top):")
    out += queue_rows(cfg, 7) or ["  (none open)"]
    top = cfg.git_toplevel()
    if top:
        out.append("Last commits:")
        out += ["  " + line for line in git(top, "log", "--oneline", "-8").splitlines()[:8]]
    rows = ledger_recent(cfg, 5)
    if rows:
        out.append(f"Last rows added to R/{cfg.data['state']['ledger']}:")
        out += rows
    inbox = pathlib.Path(os.environ.get("RESEARCH_LOOP_HOME", pathlib.Path.home() / ".research-loop")) / "INBOX.md"
    try:
        waiting = [line for line in open(inbox) if line.startswith("- [ ]") and str(cfg.root) in line]
        if waiting:
            out.append(f"Overnight runs waiting to be read: {len(waiting)} ({inbox}; tick each with [x] once its "
                       "referee report is read).")
    except OSError:
        pass
    out.append(tools_line(cfg))
    if len(out) > max_lines:
        out = out[:max_lines - 1] + [f"(digest cut at {max_lines} lines; run `research-status` for the rest)"]
    return "\n".join(out)


def subagent_context(cfg: Config, agent_type: str) -> str:
    """A shorter block for subagents: rules, paths and tools (no git history)."""
    out = ["## Research context (from the research harness; binding for this task)",
           "Hard rules:"]
    out += [f"- {r}" for r in cfg.describe_rules()]
    out.append("Where things are:")
    out += paths_block(cfg)
    out.append(tools_line(cfg))
    text = "\n".join(out)
    return text[:9500]
