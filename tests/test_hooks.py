"""Tests for the digest, subagent-context and stop-check hooks, run the way Claude Code runs them.

    python3 -m unittest tests.test_hooks -v
The stop-check cases that compile Lean or LaTeX skip when `lake` or `tectonic` is missing.
"""
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest

REPO = pathlib.Path(__file__).resolve().parents[1]
PY = "/usr/bin/python3" if os.path.exists("/usr/bin/python3") else sys.executable


def hook(name, payload, env=None):
    e = dict(os.environ, RESEARCH_RULES="/nonexistent/rules.toml", **(env or {}))
    e.pop("RESEARCH_CONFIG", None)
    r = subprocess.run([PY, str(REPO / "hooks" / name)], input=json.dumps(payload), capture_output=True, text=True,
                       timeout=300, env=e)
    return r.returncode, r.stdout, r.stderr


def git(d, *a):
    subprocess.run(["git", "-C", str(d), *a], check=True, capture_output=True,
                   env=dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
                            GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid"))


def project(config='[project]\nname = "toy"\nroot = "r"\n\n[rules]\nsealed = ["data/held"]\n'
                   'private_terms = ["Zorblax"]\nnotes = ["Ask before renting GPUs."]\n'):
    d = pathlib.Path(tempfile.mkdtemp(prefix="rh-hooks-")).resolve()
    (d / "r").mkdir()
    (d / "research.toml").write_text(config)
    (d / "r" / "QUEUE.md").write_text(textwrap.dedent("""
        | ID | Problem | Status | Owner | Attempts | Results |
        |---|---|---|---|---|---|
        | P1 | bound the chromatic number of sparse graphs | open | — | — | — |
        | P2 | an old settled one | settled | — | — | — |
        | P3 | a claimed one | in progress | researcher | — | — |
    """))
    (d / "r" / "LEDGER.md").write_text("| Claim | Status | Checked by |\n|---|---|---|\n")
    git(d, "init", "-q", "-b", "main")
    git(d, "add", "-A")
    git(d, "commit", "-q", "-m", "init")
    with open(d / "r" / "LEDGER.md", "a") as f:
        f.write("| Theorem 1 (greedy bound) | Proved | REFEREE.md |\n")
    git(d, "commit", "-qam", "ledger: theorem 1")
    return d


class DigestTest(unittest.TestCase):
    def test_digest_in_project(self):
        d = project()
        rc, out, err = hook("digest.py", {"cwd": str(d / "r"), "source": "startup"})
        self.assertEqual(rc, 0, err)
        self.assertIn("## Research context (session digest: startup; branch main)", out)
        self.assertIn("data/held/", out)
        self.assertIn("'Zorblax'", out)
        self.assertIn("Ask before renting GPUs.", out)
        self.assertIn("P1 (open) bound the chromatic", out)
        self.assertIn("P3 (in progress [researcher])", out)
        self.assertNotIn("P2", out)
        self.assertIn("Theorem 1 (greedy bound) | Proved", out)
        self.assertIn("ledger: theorem 1", out)
        self.assertLessEqual(len(out.splitlines()), 40)

    def test_silent_outside_a_project(self):
        rc, out, _ = hook("digest.py", {"cwd": tempfile.mkdtemp(), "source": "startup"})
        self.assertEqual((rc, out), (0, ""))

    def test_branch_filter(self):
        d = project('[project]\nroot = "r"\nbranches = ["research"]\n')
        rc, out, _ = hook("digest.py", {"cwd": str(d), "source": "resume"})
        self.assertEqual((rc, out), (0, ""))

    def test_broken_config_is_reported(self):
        d = project("[rules\n")
        rc, out, _ = hook("digest.py", {"cwd": str(d), "source": "startup"})
        self.assertEqual(rc, 0)
        self.assertIn("cannot be read", out)


class SubagentContextTest(unittest.TestCase):
    def test_context_json(self):
        d = project()
        rc, out, err = hook("subagent_context.py", {"cwd": str(d), "agent_type": "research:researcher",
                                                    "hook_event_name": "SubagentStart"})
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        ctx = data["hookSpecificOutput"]["additionalContext"]
        self.assertEqual(data["hookSpecificOutput"]["hookEventName"], "SubagentStart")
        self.assertIn("## Research context", ctx)
        self.assertIn("data/held/", ctx)
        self.assertIn("R/QUEUE.md", ctx)
        self.assertLess(len(ctx), 10000)

    def test_silent_outside_a_project(self):
        rc, out, _ = hook("subagent_context.py", {"cwd": tempfile.mkdtemp()})
        self.assertEqual((rc, out), (0, ""))


def transcript(d, paths):
    t = d / "transcript.jsonl"
    with open(t, "w") as f:
        for p in paths:
            f.write(json.dumps({"message": {"content": [{"type": "tool_use", "name": "Write",
                                                         "input": {"file_path": str(p), "content": "x"}}]}}) + "\n")
    return t


class StopCheckTest(unittest.TestCase):
    def setUp(self):
        self.data = pathlib.Path(tempfile.mkdtemp(prefix="rh-stop-data-"))
        self.env = {"CLAUDE_PLUGIN_DATA": str(self.data)}

    def test_nothing_edited(self):
        d = project()
        rc, out, err = hook("stop_check.py", {"cwd": str(d), "transcript_path": str(transcript(d, []))}, self.env)
        self.assertEqual(rc, 0, err)

    def test_markdown_edits_are_not_checked(self):
        d = project()
        rc, _, err = hook("stop_check.py", {"cwd": str(d), "transcript_path":
                                            str(transcript(d, [d / "r" / "QUEUE.md"]))}, self.env)
        self.assertEqual(rc, 0, err)

    def test_switch_off(self):
        d = project()
        env = dict(self.env, RESEARCH_STOP_CHECK="0")
        rc, _, _ = hook("stop_check.py", {"cwd": str(d), "transcript_path": "/nonexistent"}, env)
        self.assertEqual(rc, 0)

    @unittest.skipUnless(shutil.which("lake"), "lake not installed")
    def test_lean_file_checked_blocked_once_then_cached(self):
        d = project('[project]\nroot = "r"\n\n[lean]\nproject = "Demo"\n')
        proj = d / "r" / "Demo"
        (proj / "Demo").mkdir(parents=True)
        (proj / "lakefile.toml").write_text('name = "Demo"\ndefaultTargets = ["Demo"]\n\n[[lean_lib]]\nname = "Demo"\n')
        if os.environ.get("LEAN_TOOLCHAIN_FOR_TESTS"):
            (proj / "lean-toolchain").write_text(os.environ["LEAN_TOOLCHAIN_FOR_TESTS"] + "\n")
        bad = proj / "Demo" / "Bad.lean"
        bad.write_text("theorem bad : 1 = 2 := by sorry\n")
        t = transcript(d, [bad])
        rc, out, err = hook("stop_check.py", {"cwd": str(d), "transcript_path": str(t)}, self.env)
        self.assertEqual(rc, 2, out + err)
        self.assertIn("lean-check", err)
        self.assertIn("sorry", err)
        rc, out, err = hook("stop_check.py", {"cwd": str(d), "transcript_path": str(t), "stop_hook_active": True},
                            self.env)
        self.assertEqual(rc, 0)                      # never blocks twice in one stop sequence
        self.assertIn("still failing", json.loads(out)["systemMessage"])
        bad.write_text("theorem good : 1 + 1 = 2 := rfl\n")
        rc, _, err = hook("stop_check.py", {"cwd": str(d), "transcript_path": str(t)}, self.env)
        self.assertEqual(rc, 0, err)
        cache = json.loads((self.data / "stop-check-passed.json").read_text())
        self.assertIn(str(bad.resolve()), cache)

    @unittest.skipUnless(shutil.which("tectonic"), "tectonic not installed")
    def test_paper_checked(self):
        d = project('[project]\nroot = "r"\n')
        paper = d / "r" / "paper"
        paper.mkdir()
        (paper / "main.tex").write_text("\\documentclass{article}\n\\begin{document}\nSee \\ref{missing}.\n"
                                        "\\end{document}\n")
        t = transcript(d, [paper / "main.tex"])
        rc, out, err = hook("stop_check.py", {"cwd": str(d), "transcript_path": str(t)}, self.env)
        self.assertEqual(rc, 2, out + err)
        self.assertIn("paper-check", err)


if __name__ == "__main__":
    unittest.main()
