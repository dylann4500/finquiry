#!/usr/bin/env python3
"""SessionStart hook: print a digest (at most 40 lines) of the research state.

Fires on startup, resume, clear and compact. Prints nothing unless the session's folder is in a
project with a research.toml (and, if [project].branches is set, on one of those branches).
What it prints is added to the session's context: the hard rules, where things are, the top of
the queue, recent commits and ledger rows, overnight runs waiting to be read, and the tools.

Runs on Python 3.9 (macOS /usr/bin/python3).
"""
from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
from rh.config import ConfigError, load  # noqa: E402
from rh.context import digest, git  # noqa: E402


def main() -> int:
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except Exception:
        data = {}
    cwd = data.get("cwd") or os.getcwd()
    try:
        cfg = load(cwd)
    except ConfigError as e:
        print(f"## Research harness: research.toml cannot be read ({e}). The guard blocks tool calls until it "
              "is fixed.")
        return 0
    if cfg.file is None:
        return 0
    branch = git(cfg.root, "branch", "--show-current").strip()
    if branch and not cfg.branch_ok(branch):
        return 0
    print(digest(cfg, data.get("source", "startup"), branch))
    return 0


if __name__ == "__main__":
    sys.exit(main())
