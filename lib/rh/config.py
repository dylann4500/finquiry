"""research.toml: discovery, defaults, and the user-level rules file.

A project opts in by having a `research.toml` in some folder at or above where Claude Code runs
(usually the repository root). Every tool and hook finds it by walking up from its working
directory; `RESEARCH_CONFIG=/path/to/research.toml` overrides the search.

Rules that must hold in every session, whatever the folder (for example a sealed data folder that
lives in one repository but must never be read from anywhere), go in the user-level rules file
`~/.config/research-harness/rules.toml` (override with `RESEARCH_RULES`). It has only a [rules]
table; its lists are added to the project's, and its booleans can only switch protections on.

Python 3.9 compatible; no third-party imports.
"""
from __future__ import annotations

import copy
import fnmatch
import os
import pathlib
import subprocess
import sys

_VENDOR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_vendor")
if _VENDOR not in sys.path:
    sys.path.insert(0, _VENDOR)
try:  # Python 3.11+
    import tomllib as _toml  # type: ignore
except ImportError:  # pragma: no cover - depends on the interpreter
    import tomli as _toml  # type: ignore  # vendored

CONFIG_NAME = "research.toml"

DEFAULTS: dict = {
    "project": {
        "name": "",
        "root": ".",            # research root, relative to the folder holding research.toml
        "branches": [],         # the digest speaks only on these branches (globs); empty = every branch
    },
    "state": {
        "queue": "QUEUE.md",
        "attempts": "ATTEMPTS.md",
        "ledger": "LEDGER.md",
        "reproduce": "REPRODUCE.md",
        "problems": "problems",   # one folder per problem: <problems>/q-<ID>/RESULTS.md, REFEREE.md
    },
    "rules": {
        "sealed": [],            # folders no agent may read, list, search or edit
        "forbidden_env": [],     # environment variables no command may mention and no edit may set
        "forbidden_urls": [],    # URL fragments no network call may contain
        "private_terms": [],     # words that must never leave the machine (web search, fetch, lit search)
        "no_push": True,
        "no_merge": True,
        "safe_stash": True,
        "notes": [],             # further hard rules, in words: shown in every digest and agent brief
    },
    "lean": {
        "project": "",           # lake project folder, relative to the research root; empty = no Lean
        "library": "",           # root module name (default: the folder name)
        "forbidden": ["sorry", "admit", "native_decide"],
        "axioms": ["propext", "Classical.choice", "Quot.sound"],
    },
    "papers": {},                # PREFIX = {dir = "...", words = [...], cites = {bibkey = PREFIX}}
    "search": {
        "include": ["**/*.md", "**/*.tex"],
        "exclude": [],
    },
    "literature": {
        "library": "library",
    },
    "compute": {
        "aws_profile": "",       # empty = no AWS
        "region": "us-east-1",
        "bucket": "",            # default: research-jobs-<account id>
        "notes": [],
    },
    "loop": {
        "base": "",              # branch the run worktrees start from (default: the current branch)
        "researcher_turns": 250,
        "referee_turns": 150,
        "run_hours": 6.0,
        "max_failures": 3,
    },
}

STATE_KEYS = ("queue", "attempts", "ledger", "reproduce", "problems")


class ConfigError(Exception):
    pass


def user_rules_path() -> pathlib.Path:
    env = os.environ.get("RESEARCH_RULES")
    if env:
        return pathlib.Path(env).expanduser()
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return pathlib.Path(base) / "research-harness" / "rules.toml"


def find_config(start: "str | os.PathLike | None" = None) -> "pathlib.Path | None":
    """research.toml at or above `start` (default: the working directory), or $RESEARCH_CONFIG."""
    env = os.environ.get("RESEARCH_CONFIG")
    if env:
        p = pathlib.Path(env).expanduser()
        return p if p.is_file() else None
    try:
        d = pathlib.Path(start or os.getcwd()).expanduser().resolve()
    except OSError:
        return None
    if d.is_file():
        d = d.parent
    for cand in (d, *d.parents):
        f = cand / CONFIG_NAME
        if f.is_file():
            return f
    return None


def _read_toml(path: pathlib.Path) -> dict:
    try:
        with open(path, "rb") as f:
            return _toml.load(f)
    except _toml.TOMLDecodeError as e:
        raise ConfigError(f"{path}: {e}") from None


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def _add_rules(rules: dict, extra: dict, source: str) -> dict:
    """Combine the user-level rules with the project's: lists are joined, protections only added."""
    out = copy.deepcopy(rules)
    for k, v in extra.items():
        if k not in DEFAULTS["rules"]:
            raise ConfigError(f"{source}: unknown key rules.{k}")
        if isinstance(DEFAULTS["rules"][k], list):
            if not isinstance(v, list):
                raise ConfigError(f"{source}: rules.{k} must be a list")
            out[k] = list(out.get(k, [])) + [x for x in v if x not in out.get(k, [])]
        elif isinstance(DEFAULTS["rules"][k], bool):
            out[k] = bool(out.get(k)) or bool(v)
    return out


def _check(data: dict, source: str) -> None:
    for section, value in data.items():
        if section not in DEFAULTS:
            raise ConfigError(f"{source}: unknown section [{section}]")
        if section == "papers":
            if not isinstance(value, dict):
                raise ConfigError(f"{source}: [papers] must be a table of PREFIX = {{dir = ...}}")
            for prefix, p in value.items():
                if not isinstance(p, dict) or "dir" not in p:
                    raise ConfigError(f"{source}: papers.{prefix} needs dir = \"...\"")
            continue
        if not isinstance(value, dict):
            raise ConfigError(f"{source}: [{section}] must be a table")
        for k, v in value.items():
            if k not in DEFAULTS[section]:
                raise ConfigError(f"{source}: unknown key {section}.{k}")
            want = DEFAULTS[section][k]
            if isinstance(want, bool):
                ok = isinstance(v, bool)
            elif isinstance(want, (int, float)):
                ok = isinstance(v, (int, float)) and not isinstance(v, bool)
            else:
                ok = isinstance(v, type(want))
            if not ok:
                raise ConfigError(f"{source}: {section}.{k} should be a {type(want).__name__}")


class Config:
    """The merged configuration. `file` is None when no research.toml was found (rules only)."""

    def __init__(self, data: dict, file: "pathlib.Path | None", rules_file: "pathlib.Path | None"):
        self.data = data
        self.file = file
        self.rules_file = rules_file
        self.dir = file.parent if file else None
        self.root = (file.parent / data["project"]["root"]).resolve() if file else None

    # -- sections
    @property
    def project(self) -> dict:
        return self.data["project"]

    @property
    def rules(self) -> dict:
        return self.data["rules"]

    @property
    def lean(self) -> dict:
        return self.data["lean"]

    @property
    def papers(self) -> dict:
        return self.data["papers"]

    @property
    def search(self) -> dict:
        return self.data["search"]

    @property
    def compute(self) -> dict:
        return self.data["compute"]

    @property
    def loop(self) -> dict:
        return self.data["loop"]

    # -- paths (absolute; None without a project file)
    def path(self, key: str) -> "pathlib.Path | None":
        if self.root is None:
            return None
        if key in STATE_KEYS:
            return self.root / self.data["state"][key]
        if key == "library":
            return self.root / self.data["literature"]["library"]
        if key == "lean":
            return self.root / self.lean["project"] if self.lean["project"] else None
        raise KeyError(key)

    def lean_library(self) -> str:
        if self.lean["library"]:
            return self.lean["library"]
        p = self.path("lean")
        return p.name if p else ""

    def paper_dirs(self) -> "dict[str, pathlib.Path]":
        if self.root is None:
            return {}
        return {k: (self.root / v["dir"]).resolve() for k, v in self.papers.items()}

    def state_dir(self) -> "pathlib.Path | None":
        """R/.research: harness state that belongs in git (claimgraph pins, ...)."""
        return self.root / ".research" if self.root else None

    def cache_dir(self, name: str) -> "pathlib.Path | None":
        """R/.research/cache/<name>: rebuildable caches (gitignored by research-init)."""
        return self.root / ".research" / "cache" / name if self.root else None

    def rel(self, p: "str | os.PathLike") -> str:
        """`p` relative to the research root, for messages."""
        try:
            return os.path.relpath(p, self.root) if self.root else str(p)
        except ValueError:
            return str(p)

    def branch_ok(self, branch: str) -> bool:
        pats = self.project["branches"]
        return not pats or any(fnmatch.fnmatchcase(branch, p) for p in pats)

    def git_toplevel(self) -> "pathlib.Path | None":
        if self.root is None:
            return None
        try:
            r = subprocess.run(["git", "-C", str(self.root), "rev-parse", "--show-toplevel"],
                               capture_output=True, text=True, timeout=5)
            return pathlib.Path(r.stdout.strip()) if r.returncode == 0 and r.stdout.strip() else None
        except Exception:
            return None

    def describe_rules(self) -> "list[str]":
        """The hard rules in words, one per line (used by the digest and the subagent context)."""
        r, out = self.rules, []
        if r["private_terms"]:
            out.append("Privacy: never put these terms, or what they name, into a web search, a web fetch, a "
                       "literature or Mathlib search, or any other external service: "
                       + ", ".join(repr(t) for t in r["private_terms"]) + ". Search with generic terms only.")
        for s in r["sealed"]:
            out.append(f"Sealed: never open, list, search, decode or edit anything under {s}/.")
        for v in r["forbidden_env"]:
            out.append(f"Never mention or set the environment variable {v}.")
        for u in r["forbidden_urls"]:
            out.append(f"Never send a request whose URL contains {u}.")
        git = [w for w, on in (("never push", r["no_push"]), ("never merge or pull", r["no_merge"]),
                               ("never use bare `git stash` or `git stash pop`", r["safe_stash"])) if on]
        if git:
            out.append("Git: " + "; ".join(git) + ".")
        out += [str(n) for n in r["notes"]]
        if self.lean["project"]:
            out.append("Lean: no " + ", ".join(f"`{x}`" for x in self.lean["forbidden"]) + "; only the axioms "
                       + ", ".join(self.lean["axioms"]) + ". `lean-check FILE` must pass before you say done.")
        out.append("Honesty: never invent a number, citation, theorem number or result; every figure comes with "
                   "the script, command and output behind it. A computation is evidence within its scope, not "
                   "a proof.")
        return out


def load(start: "str | os.PathLike | None" = None, *, require: bool = False) -> Config:
    """Load research.toml (found from `start`) merged over the defaults, plus the user-level rules."""
    file = find_config(start)
    if file is None and require:
        raise ConfigError("no research.toml here or in any parent folder (run `research-init` to create one)")
    data = copy.deepcopy(DEFAULTS)
    if file is not None:
        raw = _read_toml(file)
        _check(raw, str(file))
        data = _merge(data, raw)
    rules_file = user_rules_path()
    if rules_file.is_file():
        raw = _read_toml(rules_file)
        extra = {k: v for k, v in raw.items() if k != "rules"}
        if extra:
            raise ConfigError(f"{rules_file}: only a [rules] table is allowed here")
        data["rules"] = _add_rules(data["rules"], raw.get("rules", {}), str(rules_file))
    else:
        rules_file = None
    return Config(data, file, rules_file)
