"""Tests for bin/research-loop with a fake `claude` in a throwaway git repository.

Run: python3 -m unittest tests.test_research_loop -v
Covers: runs until the queue is empty (worktrees, branches, commits, SUMMARY/INBOX, attempts copied
back), the agent definitions passed with --agents, the plugin loaded with --plugin-dir when it is not
installed, the repeated-failure stop, the auth-error stop, the signed-out stop, the STOP file,
--dry-run, and a research root below the repository root. No real Claude or AWS call is made.
"""
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import textwrap
import unittest

LOOP = pathlib.Path(__file__).resolve().parents[1] / "bin" / "research-loop"
REL = "research"

FAKE_CLAUDE = textwrap.dedent(r'''
    #!/usr/bin/env python3
    import json, os, pathlib, re, sys
    a = sys.argv[1:]
    if a[:2] == ["auth", "status"]:
        print(json.dumps({"loggedIn": os.environ.get("FAKE_AUTH", "1") == "1"})); sys.exit(0)
    if a[:2] == ["plugin", "list"]:
        print("Installed plugins:\n"); sys.exit(0)
    prompt, agent = a[a.index("-p") + 1], a[a.index("--agent") + 1]
    log = pathlib.Path(os.environ["FAKE_LOG"])
    with open(log, "a") as f:
        f.write(json.dumps({"agent": agent, "argv": a}) + "\n")
    mode = os.environ.get("FAKE_MODE", "ok")
    if mode == "autherr":
        print(json.dumps({"type": "result", "is_error": True, "result": "Failed to authenticate: OAuth session expired"}))
        sys.exit(1)
    folder = re.search(r"(\S*q-[A-Za-z0-9-]+)/", prompt).group(1)
    d = pathlib.Path(folder)
    if mode == "ok":
        d.mkdir(parents=True, exist_ok=True)
        if agent == "researcher":
            attempts = re.search(r"Append your entries to (\S+)", prompt).group(1)
            (d / "RESULTS.md").write_text("| claim | status |\n|---|---|\n| toy | proved |\n")
            with open(attempts, "a") as f:
                f.write("\n### T9 · toy · 2026-12-06 · fake\n- Approach: fake\n- Outcome: proved\n")
        else:
            (d / "REFEREE.md").write_text("| item | verdict |\n|---|---|\n| toy | CONFIRMED |\n")
    print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "num_turns": 3,
                      "result": f"{agent} finished", "total_cost_usd": 0}))
''').lstrip()

QUEUE = textwrap.dedent("""
    # Problem queue

    | ID | Problem | Status | Owner | Attempts | Results |
    |---|---|---|---|---|---|
    | P1 | first toy problem | open | — | — | — |
    | P2 | parked toy | parked | — | — | — |
    | P3 | second toy problem | open | — | — | — |
    | P4 | taken toy | in progress | someone | — | — |
""")

CONFIG = textwrap.dedent(f"""
    [project]
    name = "loop test"
    root = "{REL}"

    [loop]
    base = "main"
""")


class LoopTest(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="rloop-")).resolve()
        self.repo = self.tmp / "repo"
        root = self.repo / REL
        root.mkdir(parents=True)
        (self.repo / "research.toml").write_text(CONFIG)
        (root / "QUEUE.md").write_text(QUEUE)
        (root / "ATTEMPTS.md").write_text("# Attempts log\n\n---\n")
        g = lambda *x: subprocess.run(["git", "-C", str(self.repo), *x], check=True, capture_output=True)
        g("init", "-q", "-b", "main")
        g("add", "-A")
        g("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "init")
        self.fake = self.tmp / "claude"
        self.fake.write_text(FAKE_CLAUDE)
        self.fake.chmod(0o755)
        self.home = self.tmp / "loophome"
        self.log = self.tmp / "fake.log"

    def run_loop(self, *extra, **env):
        e = dict(os.environ, RESEARCH_LOOP_HOME=str(self.home), GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
                 GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid", FAKE_LOG=str(self.log),
                 RESEARCH_RULES=str(self.tmp / "no-rules.toml"), **env)
        e.pop("CLAUDE_CODE_OAUTH_TOKEN", None)
        e.pop("RESEARCH_CONFIG", None)
        return subprocess.run([sys.executable, str(LOOP), "--claude-bin", str(self.fake), *extra],
                              capture_output=True, text=True, env=e, timeout=300, cwd=self.repo / REL)

    def branches(self):
        out = subprocess.run(["git", "-C", str(self.repo), "branch", "--list", "loop/*"], capture_output=True, text=True)
        return [b.strip(" *+") for b in out.stdout.splitlines()]

    def test_runs_until_queue_empty(self):
        r = self.run_loop()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("queue empty", r.stdout)
        br = self.branches()
        self.assertEqual(sorted(b.split("/")[1].split("-")[0] for b in br), ["P1", "P3"])  # parked/in progress skipped
        for b in br:
            log = subprocess.run(["git", "-C", str(self.repo), "log", "--format=%s", "-2", b], capture_output=True,
                                 text=True).stdout
            self.assertIn("researcher", log)
            self.assertIn("referee", log)
            files = subprocess.run(["git", "-C", str(self.repo), "show", "--stat", "--format=", b], capture_output=True,
                                   text=True).stdout
            self.assertIn(f"{REL}/problems/q-", files)
            self.assertIn("REFEREE.md", files)
        inbox = (self.home / "INBOX.md").read_text().splitlines()
        self.assertEqual(len(inbox), 2)
        self.assertTrue(all(" ok:" in line and f"[project {self.repo / REL}]" in line for line in inbox), inbox)
        att = (self.repo / REL / "ATTEMPTS.md").read_text()
        self.assertEqual(att.count("from branch loop/"), 2)
        runs = [json.loads(line) for line in (self.home / "runs.jsonl").read_text().splitlines()]
        self.assertTrue(all(x["ok"] for x in runs))
        summary = pathlib.Path(runs[0]["summary_path"]).read_text()
        self.assertIn("researcher finished", summary)
        self.assertIn("referee finished", summary)
        self.assertEqual(json.loads((self.home / "claims.json").read_text()), {})

    def test_agent_definitions_and_plugin_dir(self):
        r = self.run_loop("--once")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        calls = [json.loads(line) for line in self.log.read_text().splitlines()]
        self.assertEqual([c["agent"] for c in calls], ["researcher", "referee"])
        argv = calls[0]["argv"]
        agents = json.loads(argv[argv.index("--agents") + 1])
        self.assertEqual(set(agents), {"researcher", "referee"})
        self.assertIn("RESULTS.md", agents["researcher"]["prompt"])
        self.assertEqual(argv[argv.index("--plugin-dir") + 1], str(LOOP.parents[1]))
        self.assertEqual(argv[argv.index("--max-turns") + 1], "250")      # [loop] default

    def test_repeated_failures_stop(self):
        q = self.repo / REL / "QUEUE.md"
        q.write_text(QUEUE + "| P5 | more | open | — | — | — |\n| P6 | more | open | — | — | — |\n")
        r = self.run_loop("--max-failures", "2", FAKE_MODE="nothing")
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertIn("2 runs in a row failed", r.stdout)
        self.assertEqual(len(self.branches()), 2)

    def test_auth_error_stops_at_once(self):
        r = self.run_loop(FAKE_MODE="autherr")
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertIn("auth", r.stdout.lower())
        self.assertEqual(len(self.branches()), 1)

    def test_signed_out_stops_before_any_run(self):
        r = self.run_loop(FAKE_AUTH="0")
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertIn("not signed in", r.stdout)
        self.assertEqual(self.branches(), [])

    def test_stop_file(self):
        self.home.mkdir(parents=True)
        (self.home / "STOP").touch()
        r = self.run_loop()
        self.assertEqual(r.returncode, 5, r.stdout + r.stderr)
        self.assertEqual(self.branches(), [])

    def test_dry_run_and_once(self):
        r = self.run_loop("--dry-run", "--once")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("would run P1-", r.stdout)
        self.assertIn("first toy problem", r.stdout)
        self.assertEqual(self.branches(), [])
        r = self.run_loop("--once", "--problem", "P3")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual([b.split("/")[1][:2] for b in self.branches()], ["P3"])

    def test_no_config_is_a_usage_error(self):
        e = dict(os.environ, RESEARCH_LOOP_HOME=str(self.home))
        e.pop("RESEARCH_CONFIG", None)
        r = subprocess.run([sys.executable, str(LOOP), "--claude-bin", str(self.fake)], capture_output=True,
                           text=True, env=e, timeout=60, cwd=self.tmp)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("research.toml", r.stderr)


if __name__ == "__main__":
    unittest.main()
