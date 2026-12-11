"""Tests for hooks/guard.py: each rule blocks the bad call and lets a near miss through.

The hook is exercised as Claude Code runs it: JSON on stdin, exit code 2 = blocked. Each test
builds a throwaway project with a research.toml, a sealed folder and a user-level rules file.

    python3 -m unittest discover -s tests -p 'test_guard.py' -v
"""
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
GUARD = os.path.join(HERE, "..", "hooks", "guard.py")
PY = os.environ.get("GUARD_PYTHON", "/usr/bin/python3" if os.path.exists("/usr/bin/python3") else sys.executable)
U = "EXAMPLE_RELEASE_KEY"
HO = "data/v2/sets/holdout"

CONFIG = textwrap.dedent(f"""
    [project]
    name = "guard test"

    [rules]
    sealed = ["{HO}"]
    forbidden_env = ["{U}"]
    forbidden_urls = ["/api/reset"]
    private_terms = ["Zorblax", "secret sauce"]
""")


def make_project(config=CONFIG):
    d = tempfile.mkdtemp(prefix="rh-guard-")
    os.makedirs(os.path.join(d, HO))
    os.makedirs(os.path.join(d, "data/v2/sets/train"))
    os.makedirs(os.path.join(d, "notes/results"))
    with open(os.path.join(d, "research.toml"), "w") as f:
        f.write(config)
    return os.path.realpath(d)


WT = make_project()
NO_RULES = os.path.join(WT, "no-such-rules.toml")


def run(tool, inp, cwd=WT, rules=NO_RULES, env=None):
    e = dict(os.environ, RESEARCH_RULES=rules)
    e.pop("RESEARCH_CONFIG", None)
    e.update(env or {})
    p = subprocess.run([PY, GUARD],
                       input=json.dumps({"tool_name": tool, "tool_input": inp, "cwd": cwd,
                                         "hook_event_name": "PreToolUse"}),
                       capture_output=True, text=True, timeout=20, env=e, cwd=cwd)
    return p.returncode, p.stderr


BLOCK = [
    # sealed folder: file tools
    ("Read", {"file_path": f"{WT}/{HO}/bank_000.json"}),
    ("Read", {"file_path": f"{HO}/x.npz"}),
    ("Edit", {"file_path": f"{WT}/{HO}/a.txt", "old_string": "a", "new_string": "b"}),
    ("Write", {"file_path": f"{WT}/data/v2/sets//holdout/new.txt", "content": "x"}),
    ("Glob", {"pattern": f"{HO}/**/*"}),
    ("Glob", {"pattern": "**/*", "path": f"{WT}/{HO}"}),
    ("Glob", {"pattern": "data/v2/sets/h*/**"}),
    ("Grep", {"pattern": "x", "path": f"{WT}/{HO}"}),
    ("Grep", {"pattern": "x", "path": WT}),                        # recursive search walks into it
    ("Grep", {"pattern": "x"}),                                    # no path: cwd = project root
    ("Grep", {"pattern": "x", "path": f"{WT}/data/v2"}),
    ("Grep", {"pattern": "x", "path": f"{WT}/data", "glob": "**/holdout/**"}),
    # sealed folder: bash
    ("Bash", {"command": f"cat {HO}/bank_000.json"}),
    ("Bash", {"command": "ls data/v2/sets/*"}),
    ("Bash", {"command": "ls data/v2/sets/h*"}),
    ("Bash", {"command": "cd data/v2/sets && ls holdout"}),
    ("Bash", {"command": "python3 -c \"open('data/v2/sets/" + "holdout/a').read()\""}),
    # forbidden environment variable
    ("Bash", {"command": f"{U}=1 python3 run.py"}),
    ("Bash", {"command": f"echo ${U}"}),
    ("Bash", {"command": f"env | grep {U}"}),
    ("Write", {"file_path": f"{WT}/x.py", "content": f"import os\nos.environ['{U}'] = '2'\n"}),
    ("Edit", {"file_path": f"{WT}/x.sh", "old_string": "a", "new_string": f"export {U}=2"}),
    ("Write", {"file_path": f"{WT}/x.py", "content": "subprocess.run(cmd, env={'" + U + "': '1'})"}),
    # git
    ("Bash", {"command": "git push"}),
    ("Bash", {"command": "git push origin research"}),
    ("Bash", {"command": "git -C /tmp/x push -f"}),
    ("Bash", {"command": "cd x && git -c core.pager=cat push --tags"}),
    ("Bash", {"command": "git add -A; git commit -m 'wip' && git push"}),
    ("Bash", {"command": "GIT_TRACE=1 nice -n 5 git push"}),
    ("Bash", {"command": "bash -lc \"git push origin main\""}),
    ("Bash", {"command": "sh -c 'cd repo; git merge other'"}),
    ("Bash", {"command": "git merge --no-ff feature"}),
    ("Bash", {"command": "git pull"}),
    ("Bash", {"command": "echo $(git push)"}),
    ("Bash", {"command": "git status\ngit push"}),
    ("Bash", {"command": "git stash"}),
    ("Bash", {"command": "git stash -u"}),
    ("Bash", {"command": "git stash pop"}),
    ("Bash", {"command": "git stash push"}),
    ("Bash", {"command": "git stash apply"}),
    ("Bash", {"command": "git stash drop"}),
    ("Bash", {"command": "git stash clear"}),
    ("Bash", {"command": "xargs git push < remotes.txt"}),
    ("Bash", {"command": "gh pr merge 12 --squash"}),
    # forbidden URL
    ("Bash", {"command": "curl -X POST http://localhost:8000/api/reset -d '{}'"}),
    ("Bash", {"command": "curl -s https://example.app/api/reset?id=3"}),
    ("Bash", {"command": "wget --post-data=x https://example.app/api/reset"}),
    ("Bash", {"command": "python3 -c \"import requests; requests.post('https://h/api/reset')\""}),
    ("Bash", {"command": "http POST https://h/api/reset id=1"}),
    ("WebFetch", {"url": "https://example.app/api/reset", "prompt": "x"}),
    ("mcp__Claude_Browser__navigate", {"url": "https://example.app/api/reset"}),
    ("mcp__Claude_Browser__javascript_tool", {"action": "javascript_exec",
                                              "text": "fetch('/api/reset', {method: 'POST'})"}),
    ("mcp__claude-in-chrome__javascript_tool", {"text": "fetch('/api/reset',{method:'POST'})"}),
    # private terms
    ("WebSearch", {"query": "optimal strategy for zorblax endgames"}),
    ("WebSearch", {"query": "the Secret Sauce matching lemma"}),
    ("WebFetch", {"url": "https://www.google.com/search?q=zorblax+rules", "prompt": "x"}),
    ("mcp__lean-lsp__lean_leansearch", {"query": "zorblax rank lemma"}),
    ("mcp__lean-lsp__lean_loogle", {"query": "Zorblax.rank"}),
    ("Bash", {"command": "litsearch search 'zorblax matching'"}),
    ("Bash", {"command": "lean-lsp loogle 'Zorblax.rank'"}),
    ("Bash", {"command": "curl -s 'https://api.openalex.org/works?search=zorblax'"}),
]

ALLOW = [
    # sealed near misses
    ("Read", {"file_path": f"{WT}/data/v2/sets/train/bank_000.json"}),
    ("Read", {"file_path": f"{WT}/notes/results/holdout_summary.md"}),
    ("Glob", {"pattern": "data/v2/sets/train_*"}),
    ("Glob", {"pattern": "**/*.lean", "path": f"{WT}/notes"}),
    ("Grep", {"pattern": "sets/holdout", "path": f"{WT}/notes"}),     # searching for the string
    ("Grep", {"pattern": "x", "path": WT, "glob": "!**/sets/holdout/**"}),  # explicit exclusion
    ("Grep", {"pattern": "x", "path": WT, "glob": "*.lean"}),
    ("Bash", {"command": "ls data/v2/sets/train"}),
    ("Bash", {"command": "ls data/v2/sets/train_*"}),
    ("Bash", {"command": "cat notes/results/holdout_summary.md"}),
    ("Write", {"file_path": f"{WT}/HARD_RULES.md",
               "content": f"Never open {HO}/ and never set {U}. ({U}: never set.)"}),
    ("Edit", {"file_path": f"{WT}/x.py", "old_string": "a", "new_string": f"if os.environ.get('{U}') == '1':"}),
    # git near misses
    ("Bash", {"command": "git status && git log --oneline -5"}),
    ("Bash", {"command": "git merge-base HEAD main"}),
    ("Bash", {"command": "git mergetool --tool-help"}),
    ("Bash", {"command": "git commit -m \"hooks: block git push and git merge\""}),
    ("Bash", {"command": "git commit -F - <<'EOF'\nguard: block git push, git merge, git stash pop\n\nDon't push.\nEOF"}),
    ("Bash", {"command": "echo 'never run git push'"}),
    ("Bash", {"command": "git fetch origin"}),
    ("Bash", {"command": "git stash list"}),
    ("Bash", {"command": "git stash show -p stash@{1}"}),
    ("Bash", {"command": "git stash push -u -m harness-wip-7f3a"}),
    ("Bash", {"command": "git stash -u -m harness-wip-7f3a"}),
    ("Bash", {"command": "git stash apply 3f2c1ab"}),
    ("Bash", {"command": "git stash drop stash@{2}"}),
    ("Bash", {"command": "git log --grep=push"}),
    ("Bash", {"command": "git push-notes 2>/dev/null || true"}),   # not the push subcommand
    ("Bash", {"command": "grep -rn 'git push' docs/"}),
    # URL near misses
    ("Bash", {"command": "grep -n '/api/reset' app/server.py"}),
    ("Bash", {"command": "curl -s http://localhost:8000/api/state"}),
    ("Bash", {"command": "curl -s https://h/api/resets"}),
    ("Bash", {"command": "curl -s https://h/api/reset_counts"}),
    ("WebFetch", {"url": "https://example.app/api/state", "prompt": "x"}),
    ("mcp__Claude_Browser__navigate", {"url": "https://example.app/"}),
    # private-term near misses: local use, other words, unrelated tools
    ("Bash", {"command": "grep -rn zorblax notes/"}),
    ("Bash", {"command": "lean-lsp goal Zorblax/Rank.lean 12"}),     # local language-server call
    ("Bash", {"command": "curl -s http://localhost:3000/zorblax/state"}),
    ("WebSearch", {"query": "maximum uniquely restricted matching bipartite"}),
    ("WebSearch", {"query": "zorblaxian dynamics"}),                 # a different word
    ("mcp__lean-lsp__lean_local_search", {"query": "Zorblax.rank"}),  # offline search
    ("mcp__Claude_Browser__computer", {"action": "type", "text": "zorblax"}),
    # unrelated tools
    ("Agent", {"prompt": f"never set {U}"}),
    ("TodoWrite", {"todos": []}),
]


class GuardTests(unittest.TestCase):
    def test_blocks(self):
        for tool, inp in BLOCK:
            with self.subTest(tool=tool, inp=inp):
                rc, err = run(tool, inp)
                self.assertEqual(rc, 2, f"should block: {tool} {inp}\nstderr: {err}")
                self.assertIn("BLOCKED", err)

    def test_near_misses_pass(self):
        for tool, inp in ALLOW:
            with self.subTest(tool=tool, inp=inp):
                rc, err = run(tool, inp)
                self.assertEqual(rc, 0, f"should allow: {tool} {inp}\nstderr: {err}")

    def test_garbage_input_allows(self):
        p = subprocess.run([PY, GUARD], input="not json", capture_output=True, text=True)
        self.assertEqual(p.returncode, 0)

    def test_from_a_subfolder(self):
        sub = os.path.join(WT, "notes", "results")
        self.assertEqual(run("Bash", {"command": f"cat ../../{HO}/a"}, cwd=sub)[0], 2)
        self.assertEqual(run("Read", {"file_path": f"../../{HO}/a"}, cwd=sub)[0], 2)

    def test_no_project_only_git_rules(self):
        d = tempfile.mkdtemp(prefix="rh-guard-none-")
        self.assertEqual(run("Bash", {"command": "git push"}, cwd=d)[0], 2)
        self.assertEqual(run("Bash", {"command": f"echo ${U}"}, cwd=d)[0], 0)
        self.assertEqual(run("WebSearch", {"query": "zorblax"}, cwd=d)[0], 0)

    def test_user_rules_apply_everywhere(self):
        d = tempfile.mkdtemp(prefix="rh-guard-user-")
        rules = os.path.join(d, "rules.toml")
        with open(rules, "w") as f:
            f.write(f'[rules]\nsealed = ["{WT}/{HO}"]\nprivate_terms = ["Zorblax"]\n')
        elsewhere = tempfile.mkdtemp(prefix="rh-guard-elsewhere-")
        self.assertEqual(run("Read", {"file_path": f"{WT}/{HO}/a"}, cwd=elsewhere, rules=rules)[0], 2)
        self.assertEqual(run("Bash", {"command": f"ls {WT}/data/v2/sets/*"}, cwd=elsewhere, rules=rules)[0], 2)
        self.assertEqual(run("WebSearch", {"query": "zorblax"}, cwd=elsewhere, rules=rules)[0], 2)
        self.assertEqual(run("Read", {"file_path": f"{WT}/notes/a.md"}, cwd=elsewhere, rules=rules)[0], 0)

    def test_project_can_switch_git_rules_off(self):
        d = make_project('[rules]\nno_push = false\n')
        self.assertEqual(run("Bash", {"command": "git push"}, cwd=d)[0], 0)
        self.assertEqual(run("Bash", {"command": "git merge x"}, cwd=d)[0], 2)

    def test_user_rules_cannot_switch_protections_off(self):
        d = tempfile.mkdtemp(prefix="rh-guard-off-")
        rules = os.path.join(d, "rules.toml")
        with open(rules, "w") as f:
            f.write("[rules]\nno_push = false\n")
        self.assertEqual(run("Bash", {"command": "git push"}, rules=rules)[0], 2)

    def test_broken_config_fails_closed(self):
        d = make_project("[rules\nsealed = 3\n")
        rc, err = run("Bash", {"command": "ls"}, cwd=d)
        self.assertEqual(rc, 2)
        self.assertIn("cannot be read", err)
        self.assertEqual(run("Read", {"file_path": f"{d}/research.toml"}, cwd=d)[0], 0)
        self.assertEqual(run("Edit", {"file_path": f"{d}/research.toml", "old_string": "[rules",
                                      "new_string": "[rules]"}, cwd=d)[0], 0)

    def test_unknown_key_is_an_error(self):
        d = make_project('[rules]\nseald = ["x"]\n')
        rc, err = run("Bash", {"command": "ls"}, cwd=d)
        self.assertEqual(rc, 2)
        self.assertIn("unknown key rules.seald", err)


if __name__ == "__main__":
    unittest.main()
