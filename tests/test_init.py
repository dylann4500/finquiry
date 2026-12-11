"""Tests for research-init, research-status and research-doctor.

    python3 -m unittest tests.test_init -v
"""
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

BIN = pathlib.Path(__file__).resolve().parents[1] / "bin"


def run(tool, *args, cwd):
    e = dict(os.environ, RESEARCH_RULES="/nonexistent/rules.toml")
    e.pop("RESEARCH_CONFIG", None)
    return subprocess.run([sys.executable, str(BIN / tool), *args], capture_output=True, text=True, cwd=cwd,
                          env=e, timeout=120)


class InitTest(unittest.TestCase):
    def setUp(self):
        self.d = pathlib.Path(tempfile.mkdtemp(prefix="rh-init-")).resolve()
        subprocess.run(["git", "init", "-q", str(self.d)], check=True)
        r = self.d / "research"
        (r / "paper").mkdir(parents=True)
        (r / "paper" / "main.tex").write_text("\\documentclass{article}\\begin{document}x\\end{document}\n")
        (r / "notes" / "sequel").mkdir(parents=True)
        (r / "notes" / "sequel" / "main.tex").write_text("\\documentclass{article}\\begin{document}y\\end{document}\n")
        (r / "lean").mkdir()
        (r / "lean" / "lakefile.toml").write_text('name = "Demo"\n\n[[lean_lib]]\nname = "DemoLib"\n')

    def test_init_finds_lean_and_papers_and_is_idempotent(self):
        r = run("research-init", "--root", "research", "--name", "toy", cwd=self.d)
        self.assertEqual(r.returncode, 0, r.stderr)
        sys.path.insert(0, str(BIN.parent / "lib"))
        from rh.config import load
        os.environ["RESEARCH_RULES"] = "/nonexistent/rules.toml"
        cfg = load(self.d)
        self.assertEqual(cfg.project["name"], "toy")
        self.assertEqual(cfg.root, self.d / "research")
        self.assertEqual(cfg.lean["project"], "lean")
        self.assertEqual(cfg.lean_library(), "DemoLib")
        self.assertEqual({k: v["dir"] for k, v in cfg.papers.items()}, {"A": "notes/sequel", "B": "paper"})
        for f in ("QUEUE.md", "ATTEMPTS.md", "LEDGER.md", "REPRODUCE.md", "problems/.gitkeep", "library/.gitkeep"):
            self.assertTrue((self.d / "research" / f).exists(), f)
        self.assertIn(".research/cache/", (self.d / ".gitignore").read_text())
        self.assertEqual((self.d / "CLAUDE.md").read_text().count("## Research harness"), 1)
        mcp = json.loads((self.d / ".mcp.json").read_text())
        self.assertIn("--disable-tools", mcp["mcpServers"]["lean-lsp"]["args"])
        # edit a state file, run again: nothing is overwritten or duplicated
        (self.d / "research" / "QUEUE.md").write_text("mine\n")
        r = run("research-init", "--root", "research", cwd=self.d)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("wrote:", r.stdout)
        self.assertEqual((self.d / "research" / "QUEUE.md").read_text(), "mine\n")
        self.assertEqual((self.d / "CLAUDE.md").read_text().count("## Research harness"), 1)
        self.assertEqual((self.d / ".gitignore").read_text().count(".research/cache/"), 1)

    def test_dry_run_writes_nothing(self):
        r = run("research-init", "--root", "research", "--dry-run", cwd=self.d)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("would write: research.toml", r.stdout)
        self.assertFalse((self.d / "research.toml").exists())

    def test_explicit_flags(self):
        r = run("research-init", "--root", "research", "--no-lean", "--paper", "M=paper", cwd=self.d)
        self.assertEqual(r.returncode, 0, r.stderr)
        text = (self.d / "research.toml").read_text()
        self.assertIn("[papers.M]", text)
        self.assertNotIn("[papers.A]", text)
        self.assertIn("# [lean]", text)
        self.assertFalse((self.d / ".mcp.json").exists())
        self.assertEqual(run("research-init", "--paper", "nonsense", cwd=self.d).returncode, 2)

    def test_status_and_doctor(self):
        run("research-init", "--root", "research", cwd=self.d)
        r = run("research-status", "--all", cwd=self.d / "research")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("P1 (open)", r.stdout)
        self.assertIn("All problems:", r.stdout)
        r = run("research-doctor", "--json", cwd=self.d)
        self.assertIn(r.returncode, (0, 1), r.stderr)
        data = json.loads(r.stdout)
        whats = [x["what"] for x in data["results"]]
        self.assertTrue(any(w.startswith("research.toml:") for w in whats), whats)
        self.assertTrue(any("Lean project" in w for w in whats), whats)
        self.assertTrue(any("LaTeX engine" in w for w in whats), whats)
        self.assertFalse(any("AWS" in w for w in whats), whats)

    def test_status_without_project(self):
        r = run("research-status", cwd=tempfile.mkdtemp())
        self.assertEqual(r.returncode, 2)
        self.assertIn("research-init", r.stderr)


if __name__ == "__main__":
    unittest.main()
