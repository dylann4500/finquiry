#!/usr/bin/env python3
"""Stop / SubagentStop hook: before a session or subagent says it is done, check what it changed.

Only in a project with a research.toml.
- Changed files are the ones this session (or this subagent) wrote with Edit/Write/MultiEdit/
  NotebookEdit, read from its own transcript, so another agent's half-finished file never blocks you.
- .lean files inside the configured Lean project  -> lean-check --brief FILE...
- .tex/.bib/.sty/.cls files in a folder (or a parent, up to the research root) holding main.tex
  -> paper-check DIR --brief
- A file whose current content already passed is skipped (cache keyed by sha256 of the content),
  so an unchanged file is never checked twice.
- On failure: exit 2 with the summary on stderr, which keeps Claude working. If the hook already
  blocked once in this stop sequence (stop_hook_active), it lets the stop through with a warning
  instead, so a loop is impossible.
- Time budget: RESEARCH_STOP_CHECK_BUDGET seconds (default 240), under the hook timeout (300).
  Set RESEARCH_STOP_CHECK=0 to switch the hook off for a session.

Runs on Python 3.9 (macOS /usr/bin/python3).
"""
from __future__ import annotations

import hashlib
import json
import os
import pathlib
import subprocess
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "lib"))
from rh.config import ConfigError, load  # noqa: E402

BIN = HERE.parent / "bin"
CACHE = pathlib.Path(os.environ.get("CLAUDE_PLUGIN_DATA") or pathlib.Path.home() / ".cache" / "research-harness") \
    / "stop-check-passed.json"
EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}


def edited_files(transcript: str) -> "list[str]":
    files: "list[str]" = []
    try:
        with open(transcript, errors="replace") as f:
            for line in f:
                if '"tool_use"' not in line:
                    continue
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                content = (d.get("message") or {}).get("content")
                if not isinstance(content, list):
                    continue
                for b in content:
                    if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") in EDIT_TOOLS:
                        p = (b.get("input") or {}).get("file_path") or (b.get("input") or {}).get("notebook_path")
                        if p and p not in files:
                            files.append(p)
    except OSError:
        pass
    return files


def sha(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        h.update(f.read())
    return h.hexdigest()


def load_cache() -> dict:
    try:
        with open(CACHE) as f:
            return json.load(f)
    except Exception:
        return {}


def save_cache(c: dict) -> None:
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    tmp = str(CACHE) + f".{os.getpid()}"
    with open(tmp, "w") as f:
        json.dump(c, f)
    os.replace(tmp, CACHE)


def paper_dir(path: str, root: str) -> "str | None":
    d = os.path.dirname(path)
    while d.startswith(root) and len(d) >= len(root):
        if os.path.exists(os.path.join(d, "main.tex")):
            return d
        d = os.path.dirname(d)
    return None


def run(cmd: "list[str]", cwd: str, timeout: float) -> "tuple[int, str]":
    try:
        r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=max(timeout, 5))
        return r.returncode, (r.stdout + r.stderr).strip()
    except subprocess.TimeoutExpired:
        return -1, f"timed out after {int(timeout)} s"
    except Exception as e:
        return -2, f"could not run: {e}"


def main() -> int:
    if os.environ.get("RESEARCH_STOP_CHECK", "1") == "0":
        return 0
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except Exception:
        return 0
    cwd = data.get("cwd") or os.getcwd()
    try:
        cfg = load(cwd)
    except ConfigError:
        return 0
    if cfg.file is None:
        return 0
    R = os.path.realpath(str(cfg.root))
    transcript = data.get("agent_transcript_path") or data.get("transcript_path") or ""
    files = [os.path.realpath(p) for p in edited_files(transcript)]
    files = [p for p in files if p.startswith(R + os.sep) and os.path.isfile(p)]
    lean_root = os.path.realpath(str(cfg.path("lean"))) if cfg.lean["project"] else None
    lean = [p for p in files if lean_root and p.endswith(".lean") and p.startswith(lean_root + os.sep)
            and os.sep + ".lake" + os.sep not in p]
    papers: "dict[str, list[str]]" = {}
    for p in files:
        if p.endswith((".tex", ".bib", ".sty", ".cls")):
            d = paper_dir(p, R)
            if d:
                papers.setdefault(d, []).append(p)

    cache = load_cache()
    lean = [p for p in lean if cache.get(p) != sha(p)]
    papers = {d: ps for d, ps in papers.items() if any(cache.get(p) != sha(p) for p in ps)}
    if not lean and not papers:
        return 0

    budget = float(os.environ.get("RESEARCH_STOP_CHECK_BUDGET", "240"))
    t0 = time.time()
    failures: "list[str]" = []
    passed: "list[str]" = []
    if lean:
        rc, out = run([str(BIN / "lean-check"), "--brief", *lean], lean_root, budget - (time.time() - t0))
        if rc == 0:
            passed += lean
        else:
            failures.append(f"lean-check {' '.join(os.path.relpath(p, R) for p in lean)} (exit {rc}):\n{out}")
    for d, ps in papers.items():
        left = budget - (time.time() - t0)
        if left < 20:
            failures.append(f"paper-check {os.path.relpath(d, R)}: not run (time budget spent); run it yourself")
            continue
        rc, out = run([str(BIN / "paper-check"), d, "--brief"], d, left)
        if rc == 0:
            passed += ps
        else:
            failures.append(f"paper-check {os.path.relpath(d, R)} (exit {rc}):\n{out}")

    if passed:
        cache = load_cache()
        for p in passed:
            try:
                cache[p] = sha(p)
            except OSError:
                pass
        save_cache(cache)
    if not failures:
        return 0
    msg = "\n\n".join(failures)
    if len(msg) > 6000:
        msg = msg[:6000] + "\n... (truncated)"
    if data.get("stop_hook_active"):
        print(json.dumps({"systemMessage": "Research stop check still failing (not blocking twice):\n" + msg[:1500]}))
        return 0
    sys.stderr.write("Research stop check: files you changed do not pass. Fix them (or say plainly in your "
                     "reply that they are unfinished) before finishing.\n\n" + msg + "\n")
    return 2


if __name__ == "__main__":
    sys.exit(main())
