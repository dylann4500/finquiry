#!/usr/bin/env python3
"""SubagentStart hook: give every subagent in a research project the hard rules and paths.

Subagents do not see the SessionStart digest, and plugin agent definitions are static files, so
this is how a researcher or referee learns the project's rules, where the queue, attempts and
ledger live, and which tools exist. The text goes in as additionalContext. Prints nothing outside
a project with a research.toml.

Runs on Python 3.9 (macOS /usr/bin/python3).
"""
from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
from rh.config import ConfigError, load  # noqa: E402
from rh.context import subagent_context  # noqa: E402


def main() -> int:
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except Exception:
        data = {}
    cwd = data.get("cwd") or os.getcwd()
    try:
        cfg = load(cwd)
    except ConfigError:
        return 0
    if cfg.file is None:
        return 0
    text = subagent_context(cfg, str(data.get("agent_type") or ""))
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "SubagentStart", "additionalContext": text}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
