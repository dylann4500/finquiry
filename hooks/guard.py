#!/usr/bin/env python3
"""PreToolUse guard: enforce the project's hard rules before a tool call runs.

Claude Code runs this before every tool call with the call as JSON on stdin. Exit 2 with the
reason on stderr blocks the call; exit 0 lets it through. The rules come from research.toml
([rules], found by walking up from the session's folder) plus the user-level rules file
(~/.config/research-harness/rules.toml), so a rule written there holds in every session.

  sealed          folders no agent may read, list, search, edit or name in a shell command
  forbidden_env   environment variables no command may mention and no edit may set
  forbidden_urls  URL fragments no network call (shell, WebFetch, browser) may contain
  private_terms   words that never go to WebSearch, WebFetch, remote search tools, or a shell
                  network call to a non-local host
  no_push / no_merge / safe_stash   git push; git merge / pull / gh pr merge; bare git stash,
                  stash pop and the other forms that act on someone else's stash entry

With no research.toml and no rules file, only the git rules apply (they default to on); set them
to false in research.toml to switch them off for a project. If research.toml cannot be read, the
guard fails closed: it blocks everything except editing the config file, and says why.

Runs on Python 3.9 (macOS /usr/bin/python3): no match statements, no 3.10+ syntax.
"""
from __future__ import annotations

import fnmatch
import json
import os
import re
import shlex
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
from rh.config import CONFIG_NAME, ConfigError, load, user_rules_path  # noqa: E402

FILE_TOOLS = ("Read", "Edit", "Write", "MultiEdit", "NotebookEdit", "NotebookRead")
EDIT_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")
BROWSER_PREFIXES = ("mcp__Claude_Browser__", "mcp__claude-in-chrome__", "mcp__playwright__", "mcp__puppeteer__")
# MCP tools that send their query to a remote service (private terms are checked in all their inputs)
REMOTE_SEARCH = re.compile(r"^mcp__.*(loogle|leansearch|leanfinder|hammer_premise|state_search|web_search|"
                           r"websearch|search_web|brave|tavily|exa|perplexity|firecrawl)", re.I)
LOCAL_HOST = re.compile(r"^(localhost|127\.\d+\.\d+\.\d+|\[::1\]|0\.0\.0\.0|[\w.-]+\.localhost|[\w.-]+\.test)"
                        r"(:\d+)?$", re.I)
NET_RE = re.compile(
    r"\b(curl|wget|xh|httpie|ncat|nc|socat|aria2c|lynx|links|w3m)\b"
    r"|(^|[\s;&|(])https?\s"            # httpie's `http` / `https` commands
    r"|requests\.|urllib|urlopen|httpx|aiohttp|http\.client|fetch\s*\(|axios|XMLHttpRequest"
    r"|Invoke-WebRequest|Invoke-RestMethod", re.I)
URL_HOST_RE = re.compile(r"\b(?:https?|wss?)://([^/\s'\"?#]+)", re.I)

SHELLS = {"bash", "sh", "zsh", "dash", "ksh", "fish"}
WRAPPERS = {"sudo", "env", "nice", "nohup", "time", "command", "exec", "xargs", "caffeinate",
            "timeout", "gtimeout", "stdbuf", "ionice", "builtin", "doas", "chronic", "unbuffer"}
SEPARATORS = {";", "&&", "||", "|", "&", "(", ")", "|&", ";;", "{", "}", "!", "then", "do",
              "else", "elif", "if", "while", "until"}
GIT_OPTS_WITH_ARG = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path",
                     "--config-env", "--super-prefix", "--attr-source", "--list-cmds"}


class Block(Exception):
    pass


def _strings(obj) -> list[str]:
    if isinstance(obj, str):
        return [obj]
    if isinstance(obj, dict):
        return [s for v in obj.values() for s in _strings(v)]
    if isinstance(obj, list):
        return [s for v in obj for s in _strings(v)]
    return []


# ---------------------------------------------------------------------------- sealed folders

class Sealed:
    """One sealed folder. Matched by its last two path segments anywhere in a path or command
    (so every clone and worktree is covered), and by its absolute location when it is relative
    to a research root."""

    def __init__(self, spec: str, root: str | None):
        segs = [s for s in spec.strip().replace("\\", "/").split("/") if s and s != "."]
        if not segs:
            raise ConfigError(f"empty sealed path {spec!r}")
        self.spec = "/".join(segs)
        self.leaf = segs[-1]
        self.parent = segs[-2] if len(segs) > 1 else None
        self.suffixes = ["/".join(segs[i:]) for i in range(len(segs))]
        if os.path.isabs(spec) or spec.startswith("~"):
            self.abs = os.path.realpath(os.path.expanduser(spec))
        elif root:
            self.abs = os.path.realpath(os.path.join(root, spec))
        else:
            self.abs = None
        leaf = re.escape(self.leaf)
        if self.parent:
            self.path_re = re.compile(re.escape(self.parent) + r"/+" + leaf, re.I)
            self.seg_re = re.compile(re.escape(self.parent) + r"/+([^\s/'\"]+)")
            self.words = [re.compile(r"\b" + re.escape(self.parent) + r"\b", re.I),
                          re.compile(r"\b" + leaf + r"\b", re.I)]
        else:
            self.path_re = re.compile(r"(?:^|[/\s'\"=(])" + leaf + r"(?=/|$|[\s'\");|&])", re.I)
            self.seg_re = None
            self.words = []
        self.exclude_hint = f"!**/{self.parent + '/' if self.parent else ''}{self.leaf}/**"

    def glob_hits(self, text: str) -> bool:
        """True if a glob such as parent/h* or parent/* could expand to the sealed folder."""
        if not self.seg_re:
            return False
        for seg in self.seg_re.findall(text):
            if any(c in seg for c in "*?[") and fnmatch.fnmatchcase(self.leaf, seg.replace("**", "*")):
                return True
        return False

    def hits_path(self, p: str) -> bool:
        if self.path_re.search(p) or self.glob_hits(p):
            return True
        if self.abs:
            rp = os.path.realpath(p) if os.path.isabs(p) else p
            return rp == self.abs or rp.startswith(self.abs + os.sep)
        return False

    def hits_text(self, text: str) -> bool:
        if self.path_re.search(text) or self.glob_hits(text):
            return True
        return bool(self.words) and all(w.search(text) for w in self.words)

    def below(self, root: str, cwd: str) -> str | None:
        """If a recursive search rooted at `root` would walk into this folder, return the folder."""
        try:
            p = os.path.expanduser(root or cwd or ".")
            if not os.path.isabs(p):
                p = os.path.join(cwd or os.getcwd(), p)
            p = os.path.realpath(p)
            if os.path.isfile(p):
                return None
            if self.abs and (self.abs == p or self.abs.startswith(p.rstrip(os.sep) + os.sep)) \
                    and os.path.isdir(self.abs):
                return self.abs
            tails = list(self.suffixes)
            if self.parent and os.path.basename(p) == self.parent:
                tails.append(self.leaf)
            for t in tails:
                if os.path.isdir(os.path.join(p, t)):
                    return os.path.join(p, t)
            kids = os.listdir(p)
            if len(kids) <= 300:
                for k in kids:
                    c = os.path.join(p, k, self.spec)
                    if os.path.isdir(c):
                        return c
        except Exception:
            pass
        return None


# ---------------------------------------------------------------------------- rules

class Rules:
    def __init__(self, cfg):
        r = cfg.rules
        root = str(cfg.root) if cfg.root else None
        self.sealed = [Sealed(s, root) for s in r["sealed"]]
        self.env = list(r["forbidden_env"])
        self.env_assign = [re.compile(
            re.escape(v) + r"""['"]?\s*(=(?!=)|:\s*['"\d])|environ\s*\[\s*['"]""" + re.escape(v)
            + r"""|(setdefault|putenv|setenv)\s*\(\s*['"]""" + re.escape(v) + r"|export\s+" + re.escape(v))
            for v in self.env]
        self.urls = [(u, re.compile(re.escape(u) + r"(?![\w-])")) for u in r["forbidden_urls"]]
        self.terms = [(t, re.compile(r"(?<![\w])" + re.escape(t) + r"(?![\w])", re.I)) for t in r["private_terms"]]
        self.no_push, self.no_merge, self.safe_stash = r["no_push"], r["no_merge"], r["safe_stash"]

    # -- paths
    def check_path(self, path: str, cwd: str, what: str) -> None:
        if not path:
            return
        for spelling in _resolve(path, cwd):
            for s in self.sealed:
                if s.hits_path(spelling):
                    raise Block(f"{what} touches the sealed folder {s.spec}/. Hard rule: never open, list, "
                                "search, decode or edit anything there.")

    def check_env_edit(self, inp: dict) -> None:
        for v, rx in zip(self.env, self.env_assign):
            if any(rx.search(x) for x in _strings(inp)):
                raise Block(f"this edit sets {v} (hard rule: never set it).")

    def private_term(self, text: str) -> str | None:
        for t, rx in self.terms:
            if rx.search(text):
                return t
        return None

    def check_private(self, texts: list[str], what: str) -> None:
        for x in texts:
            t = self.private_term(x)
            if t:
                raise Block(f"{what} would send the private term {t!r} outside this machine. Hard rule: "
                            "search with generic terms only (translate the question into general terms first).")


def _resolve(path: str, cwd: str) -> list[str]:
    """The spellings of a path worth checking: as given, absolute, and with links resolved."""
    out = [path]
    try:
        p = os.path.expanduser(path)
        if not os.path.isabs(p):
            p = os.path.join(cwd or os.getcwd(), p)
        out.append(os.path.normpath(p))
        out.append(os.path.realpath(p))
    except Exception:
        pass
    return out


# ---------------------------------------------------------------------------- bash

def _strip_heredocs(cmd: str) -> str:
    """Drop heredoc bodies (commit messages and file contents are text, not commands)."""
    out, lines, i = [], cmd.split("\n"), 0
    while i < len(lines):
        line = lines[i]
        out.append(line)
        tags = re.findall(r"<<-?\s*(['\"]?)([A-Za-z_][\w]*)\1", line)
        i += 1
        for _, tag in tags:
            while i < len(lines) and lines[i].strip() != tag:
                i += 1
            i += 1  # skip the terminator
    return "\n".join(out)


def _tokens(cmd: str) -> list[str]:
    cmd = cmd.replace("`", " ; ").replace("$(", " ; ( ")
    cmd = cmd.replace("\n", " ; ")
    lex = shlex.shlex(cmd, posix=True, punctuation_chars=";&|()")
    lex.whitespace_split = True
    lex.commenters = ""
    return list(lex)


def _segments(tokens: list[str]) -> list[list[str]]:
    segs, cur = [], []
    for t in tokens:
        if t in SEPARATORS or (t and set(t) <= set(";&|()")):
            if cur:
                segs.append(cur)
            cur = []
        else:
            cur.append(t)
    if cur:
        segs.append(cur)
    return segs


def _command_words(seg: list[str]) -> list[str]:
    """Strip env assignments and wrapper programs (sudo, env, nice, xargs ...) off a segment."""
    i = 0
    while i < len(seg):
        t = seg[i]
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", t):
            i += 1
            continue
        base = os.path.basename(t)
        if base in WRAPPERS:
            i += 1
            while i < len(seg) and (seg[i].startswith("-") or re.match(r"^[\d.]+[smhd]?$", seg[i])
                                    or re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", seg[i])):
                # options of the wrapper and their numeric values (nice -n 10, timeout 30)
                if seg[i] in ("-n", "-u", "-g", "-I", "-L", "-P", "-s") and i + 1 < len(seg):
                    i += 1
                i += 1
            continue
        break
    return seg[i:]


STASH_HELP = ("The stash stack is shared with every other session and worktree. Use "
              "`git stash push -u -m <unique-tag>`, then `git stash apply <sha>` and `git stash drop "
              "stash@{n}` for your own entry (found by its tag), or better a temporary WIP commit.")


def _check_git(words: list[str], rules: Rules) -> None:
    i = 1
    while i < len(words):
        t = words[i]
        if t in GIT_OPTS_WITH_ARG:
            i += 2
            continue
        if t.startswith("-"):
            i += 1
            continue
        break
    if i >= len(words):
        return
    sub, args = words[i], words[i + 1:]
    if sub == "push" and rules.no_push:
        raise Block("`git push` is blocked (hard rule: never push). Commit locally; the owner pushes.")
    if sub == "merge" and rules.no_merge:
        raise Block("`git merge` is blocked (hard rule: never merge). To take files from another branch "
                    "use `git checkout <branch> -- <paths>` or `git cherry-pick`, or leave it to the owner.")
    if sub == "pull" and rules.no_merge:
        raise Block("`git pull` is blocked: it merges (hard rule: never merge). Use `git fetch` and look.")
    if sub == "stash" and rules.safe_stash:
        _check_stash(args)


def _check_stash(args: list[str]) -> None:
    opts = [a for a in args if a.startswith("-")]
    has_msg = any(o in ("-m", "--message") or o.startswith("--message=") or (o.startswith("-m") and len(o) > 2)
                  for o in opts)
    sub = None
    if args and not args[0].startswith("-"):
        sub = args[0]
    if sub is None:
        if has_msg:
            return  # `git stash -u -m tag` is `push -m`
        raise Block("bare `git stash` is blocked. " + STASH_HELP)
    rest = args[1:]
    rest_pos = [a for a in rest if not a.startswith("-")]
    if sub == "pop":
        raise Block("`git stash pop` is blocked: it may pop another session's entry. " + STASH_HELP)
    if sub in ("push", "save"):
        if sub == "save" and rest_pos:
            raise Block("`git stash save` is blocked; use `git stash push -u -m <unique-tag>`. " + STASH_HELP)
        if not has_msg:
            raise Block("`git stash push` without `-m <unique-tag>` is blocked. " + STASH_HELP)
        return
    if sub in ("apply", "drop", "branch") and not [a for a in rest_pos if a != sub]:
        if sub == "branch":
            raise Block("`git stash branch` is blocked (it drops an entry). " + STASH_HELP)
        raise Block(f"`git stash {sub}` without an explicit entry acts on stash@{{0}}, which may be "
                    "another session's. " + STASH_HELP)
    if sub == "branch":
        raise Block("`git stash branch` is blocked (it drops an entry). " + STASH_HELP)
    if sub == "clear":
        raise Block("`git stash clear` is blocked: it deletes every session's stashes. " + STASH_HELP)
    # list, show, create, store, apply <ref>, drop <ref>: allowed


def _check_words(words: list[str], rules: Rules, depth: int) -> None:
    if not words:
        return
    base = os.path.basename(words[0])
    if base == "git":
        _check_git(words, rules)
    elif base in SHELLS or base == "eval":
        # bash -c "..." / eval "...": check the inner command too
        inner = None
        if base == "eval":
            inner = " ".join(words[1:])
        else:
            for j, w in enumerate(words[1:], 1):
                if w == "-c" or (w.startswith("-") and not w.startswith("--") and "c" in w[1:]):
                    if j + 1 < len(words):
                        inner = words[j + 1]
                    break
        if inner and depth < 4:
            _check_bash_structure(inner, rules, depth + 1)
    elif base == "gh" and len(words) > 2 and words[1] == "pr" and words[2] == "merge" and rules.no_merge:
        raise Block("`gh pr merge` is blocked (hard rule: never merge).")


def _check_bash_structure(cmd: str, rules: Rules, depth: int = 0) -> None:
    for seg in _segments(_tokens(_strip_heredocs(cmd))):
        _check_words(_command_words(seg), rules, depth)


GIT_FALLBACK_RE = re.compile(
    r"(^|[\s;&|(`])git(\s+(-C|-c)\s+\S+|\s+--?[\w-]+(=\S+)?)*\s+(push|merge|pull)(?![\w-])")
STASH_FALLBACK_RE = re.compile(r"(^|[\s;&|(`])git\s+stash(\s*$|\s*[;&|)]|\s+pop\b|\s+-u\s*$)", re.M)


def check_bash(cmd: str, cwd: str, rules: Rules) -> None:
    text = _strip_heredocs(cmd)
    for v in rules.env:
        if v in cmd:
            raise Block(f"commands may not mention {v} (hard rule: never set it).")
    for s in rules.sealed:
        if s.hits_text(text):
            raise Block(
                f"this command names the sealed folder {s.spec}/. Hard rule: never open, list, search, "
                "decode or edit anything there. To search source code for the string, use the Grep tool "
                f"with `glob: \"{s.exclude_hint}\"`.")
    if NET_RE.search(text):
        for u, rx in rules.urls:
            if rx.search(text):
                raise Block(f"network calls to {u} are blocked (hard rule). Read the code instead.")
    if rules.terms:
        hosts = [h for h in URL_HOST_RE.findall(text) if not LOCAL_HOST.match(h)]
        words = [os.path.basename(w[0]) for w in (_command_words(s) for s in _safe_segments(text)) if w]
        remote_lean = "lean-lsp" in words and re.search(r"\b(loogle|leansearch|leanfinder|hammer_premise)\b", text)
        if hosts or "litsearch" in words or remote_lean:
            t = rules.private_term(text)
            if t:
                raise Block(f"this command would send the private term {t!r} to an outside service. Hard rule: "
                            "search with generic terms only.")
    try:
        _check_bash_structure(cmd, rules)
    except Block:
        raise
    except Exception:
        if (rules.no_push or rules.no_merge) and GIT_FALLBACK_RE.search(text):
            raise Block("this looks like `git push/merge/pull` (the command could not be parsed exactly, "
                        "so the guard is conservative). Hard rule: never push or merge.")
        if rules.safe_stash and STASH_FALLBACK_RE.search(text):
            raise Block("this looks like a bare `git stash` or `git stash pop`. Use "
                        "`git stash push -u -m <unique-tag>` or a WIP commit.")


def _safe_segments(text: str) -> list[list[str]]:
    try:
        return _segments(_tokens(text))
    except Exception:
        return [text.split()]


# ---------------------------------------------------------------------------- dispatcher

def check(tool: str, inp: dict, cwd: str, rules: Rules) -> None:
    if not isinstance(inp, dict):
        return
    if tool == "Bash":
        check_bash(str(inp.get("command", "")), cwd, rules)
        return
    if tool in FILE_TOOLS:
        rules.check_path(str(inp.get("file_path") or inp.get("notebook_path") or ""), cwd, tool)
        if tool in EDIT_TOOLS:
            rules.check_env_edit(inp)
        return
    if tool == "Glob":
        rules.check_path(str(inp.get("path") or ""), cwd, "Glob")
        pat = str(inp.get("pattern") or "")
        for s in rules.sealed:
            if s.path_re.search(pat) or s.glob_hits(pat):
                raise Block(f"Glob pattern points into the sealed folder {s.spec}/.")
        return
    if tool == "Grep":
        root = str(inp.get("path") or "")
        rules.check_path(root, cwd, "Grep")
        glob = str(inp.get("glob") or "")
        for s in rules.sealed:
            if not glob.startswith("!") and (
                    s.path_re.search(glob) or s.glob_hits(glob)
                    or (re.search(r"(^|/)" + re.escape(s.leaf) + r"(/|$)", glob, re.I) and s.below(root, cwd))):
                raise Block(f"Grep glob points into the sealed folder {s.spec}/.")
            if not glob and not inp.get("type"):
                below = s.below(root, cwd)
                if below:
                    raise Block(f"this recursive Grep would read the sealed folder ({below}). Narrow `path`, or "
                                f"add `glob: \"{s.exclude_hint}\"` to exclude it (ripgrep honours it).")
        return
    if tool == "WebSearch":
        rules.check_private(_strings(inp), "this web search")
        return
    if tool == "WebFetch":
        url = str(inp.get("url") or "")
        for u, rx in rules.urls:
            if rx.search(url):
                raise Block(f"requests to {u} are blocked (hard rule).")
        rules.check_private([url], "this fetch")
        return
    if tool.startswith(BROWSER_PREFIXES):
        for u, rx in rules.urls:
            if any(rx.search(x) for x in _strings(inp)):
                raise Block(f"requests to {u} are blocked (hard rule).")
        return
    if REMOTE_SEARCH.search(tool):
        rules.check_private(_strings(inp), f"{tool}")
        return


def _is_config_edit(tool: str, inp: dict) -> bool:
    p = str((inp or {}).get("file_path") or "")
    return tool in FILE_TOOLS and (os.path.basename(p) == CONFIG_NAME or
                                   os.path.realpath(os.path.expanduser(p)) == str(user_rules_path()))


def main() -> int:
    raw = sys.stdin.read()
    try:
        data = json.loads(raw) if raw.strip() else {}
    except Exception:
        return 0
    tool = str(data.get("tool_name", ""))
    inp = data.get("tool_input") or {}
    cwd = str(data.get("cwd") or os.getcwd())
    try:
        rules = Rules(load(cwd))
    except ConfigError as e:
        if _is_config_edit(tool, inp):
            return 0
        sys.stderr.write(f"BLOCKED by the research guard ({tool}): the research configuration cannot be read, so "
                         f"the hard rules are unknown: {e}. Fix that file first (Read/Edit/Write on it are "
                         "allowed).\n")
        return 2
    try:
        check(tool, inp, cwd, rules)
    except Block as b:
        sys.stderr.write(f"BLOCKED by the research guard ({tool}): {b}\n")
        return 2
    except Exception as e:  # never brick a session over a guard bug; fall back to raw text checks
        text = json.dumps(inp)
        if any(v in text for v in rules.env) and tool == "Bash" or \
                (tool != "Grep" and any(s.path_re.search(text) for s in rules.sealed)):
            sys.stderr.write(f"BLOCKED by the research guard ({tool}): matches a hard-rule pattern "
                             f"(guard error {type(e).__name__}; conservative block).\n")
            return 2
        sys.stderr.write(f"research guard internal error ({type(e).__name__}: {e}); allowed.\n")
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
