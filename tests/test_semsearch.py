"""Tests for bin/semsearch (needs `uv run --script bin/semsearch setup` to have been run once).

Run: python3 -m unittest tests.test_semsearch -v
Covers, on a small synthetic research folder (its own index folder; the real index is not touched):
chunk line ranges, incremental re-indexing by file hash, --paths, name-following to a defining section,
the MCP tool, that a query makes no network call (the in-process guard, and a whole query run
under macOS's network-deny sandbox), and research.toml's [search] include/exclude.
"""
import json
import os
import pathlib
import shutil
import subprocess
import tempfile
import textwrap
import time
import unittest

TOOL = pathlib.Path(__file__).resolve().parents[1] / "bin" / "semsearch"
MODEL_DIR = pathlib.Path(os.environ.get("SEMSEARCH_MODELS") or
                         pathlib.Path.home() / ".cache" / "research-harness" / "semsearch-models")
READY = MODEL_DIR.exists() and any(MODEL_DIR.iterdir()) and shutil.which("uv")


def run(*args, root=None, index=None, timeout=600, prefix=()):
    env = dict(os.environ)
    if index:
        env["SEMSEARCH_INDEX_DIR"] = str(index)
    cmd = [*prefix, str(TOOL), *args] + (["--root", str(root)] if root and args and args[0] not in ("mcp",) else [])
    return subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=timeout)


RESULTS = textwrap.dedent("""
    # Toy results

    ## 1. Theorem Q: the colouring bound

    **Theorem Q (proved).** Every graph of maximum degree d is (d+1)-colourable.

    *Proof.* Colour the vertices greedily in any order; a vertex has at most d coloured neighbours when
    it is reached, so one of d+1 colours is free.

    ## 2. Failed approaches

    Spectral bounds did not help: the largest eigenvalue can exceed the degree bound on irregular graphs.
""")
REFEREE = textwrap.dedent("""
    # Referee report on RESULTS.md

    | # | item | verdict |
    |---|---|---|
    | 1 | Theorem Q: the greedy counting argument | CONFIRMED |
""")
ATTEMPTS = textwrap.dedent("""
    # Attempts log

    ### T1 · P9 · 2026-12-06 · toy
    - Approach: a probabilistic construction of sparse expanders with high girth
    - Outcome: failed
    - Why it failed: the deletion step destroys expansion when the girth bound is large.
""")


@unittest.skipUnless(READY, "run `uv run --script bin/semsearch setup` first")
class SynthTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = pathlib.Path(tempfile.mkdtemp(prefix="sem-"))
        (cls.root / "theory" / "toy").mkdir(parents=True)
        (cls.root / "theory" / "toy" / "RESULTS.md").write_text(RESULTS)
        (cls.root / "theory" / "toy" / "REFEREE.md").write_text(REFEREE)
        (cls.root / "theory" / "ATTEMPTS.md").write_text(ATTEMPTS)
        (cls.root / "paper").mkdir()
        (cls.root / "paper" / "main.tex").write_text(
            "\\section{Intro}\nWe study colourings.\n\n\\begin{theorem}\\label{thm:x}Brooks-type bound.\\end{theorem}\n")
        (cls.root / "tools" / ".cache").mkdir(parents=True)
        (cls.root / "tools" / ".cache" / "ignored.md").write_text("cache files are never indexed")
        cls.index = cls.root / "index"
        r = run("index", root=cls.root, index=cls.index)
        assert r.returncode == 0, r.stderr
        cls.first = json.loads(r.stdout.strip().splitlines()[-1])

    def search(self, *args):
        r = run(*args, "--json", root=self.root, index=self.index)
        self.assertIn(r.returncode, (0, 1), r.stderr)
        return json.loads(r.stdout) if r.stdout.strip() else []

    def test_index_and_line_ranges(self):
        self.assertEqual(self.first["files"], 4)   # the .cache file is skipped
        meta = json.loads((self.index / "index.json").read_text())
        lines = (self.root / "theory" / "toy" / "RESULTS.md").read_text().splitlines()
        for c in meta["chunks"]:
            if c["path"] == "theory/toy/RESULTS.md":
                block = "\n".join(lines[c["start"] - 1:c["end"]])
                self.assertIn(c["text"].splitlines()[0].strip(), block)

    def test_incremental(self):
        r = run("index", root=self.root, index=self.index)
        self.assertEqual(json.loads(r.stdout.strip().splitlines()[-1])["changed"], 0)
        p = self.root / "theory" / "ATTEMPTS.md"
        p.write_text(ATTEMPTS + "\n### T2 · P9 · 2026-12-07 · toy\n- Approach: semidefinite relaxation\n")
        r = run("index", root=self.root, index=self.index)
        st = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual((st["changed"], st["files"]), (1, 4))
        self.assertLessEqual(st["embedded"], 3)

    def test_meaning_paths_and_links(self):
        res = self.search("why did the expander construction fail", "-k", "3")
        self.assertEqual(res[0]["path"], "theory/ATTEMPTS.md")
        res = self.search("colouring", "--paths", "paper/**")
        self.assertTrue(res and all(r["path"].startswith("paper/") for r in res))
        # the referee names the argument; the proof never does: the linked section must come with it
        res = self.search("greedy counting argument", "-k", "4")
        paths = [(r["path"], r.get("linked_from")) for r in res]
        self.assertTrue(any(p == "theory/toy/RESULTS.md" for p, _ in paths), paths)

    def test_mcp(self):
        env = dict(os.environ, SEMSEARCH_INDEX_DIR=str(self.index))
        msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "semsearch", "arguments": {
                    "query": "greedy colouring proof", "k": 2, "root": str(self.root)}}}]
        p = subprocess.run([str(TOOL), "mcp"], input="\n".join(json.dumps(m) for m in msgs) + "\n",
                           capture_output=True, text=True, env=env, timeout=300)
        out = [json.loads(l) for l in p.stdout.splitlines() if l.strip()]
        self.assertEqual(out[0]["result"]["serverInfo"]["name"], "semsearch")
        self.assertEqual(out[1]["result"]["tools"][0]["name"], "semsearch")
        text = out[2]["result"]["content"][0]["text"]
        self.assertIn("theory/toy/RESULTS.md:", text)

    def test_no_network(self):
        # 1. inside the process every route out is refused
        r = run("selftest-net")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("CONNECTED", r.stdout)
        # 2. a whole query (uv, imports, model load, search) runs with the network denied by the OS
        if shutil.which("sandbox-exec"):
            r = run("colouring bound", "--json", root=self.root, index=self.index,
                    prefix=("sandbox-exec", "-p", "(version 1)(allow default)(deny network*)"))
            self.assertEqual(r.returncode, 0, r.stderr[-2000:])
            self.assertTrue(json.loads(r.stdout))


@unittest.skipUnless(READY, "semsearch not set up")
class ConfigTest(unittest.TestCase):
    def test_include_exclude_from_research_toml(self):
        d = pathlib.Path(tempfile.mkdtemp(prefix="sem-cfg-")).resolve()
        (d / "research.toml").write_text('[project]\nroot = "r"\n\n[search]\ninclude = ["**/*.md", "**/*.lean"]\n'
                                         'exclude = ["drafts/**"]\n')
        (d / "r" / "drafts").mkdir(parents=True)
        (d / "r" / "notes.md").write_text("# Notes\n\nThe greedy colouring argument for bounded degree.\n")
        (d / "r" / "drafts" / "old.md").write_text("# Old\n\nThe greedy colouring argument, an old draft.\n")
        (d / "r" / "Proof.lean").write_text("-- greedy colouring\ntheorem greedy_colouring : True := trivial\n")
        (d / "r" / "paper.tex").write_text("\\section{Greedy colouring}\nThe greedy argument.\n")
        env = dict(os.environ)
        env.pop("SEMSEARCH_INDEX_DIR", None)
        r = subprocess.run([str(TOOL), "greedy colouring", "-k", "10", "--json"], capture_output=True, text=True,
                           env=env, timeout=600, cwd=d)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        paths = {x["path"] for x in json.loads(r.stdout)}
        self.assertIn("notes.md", paths)
        self.assertIn("Proof.lean", paths)
        self.assertNotIn("drafts/old.md", paths)
        self.assertNotIn("paper.tex", paths)
        self.assertTrue((d / "r" / ".research" / "cache" / "semsearch" / "index.json").exists())


if __name__ == "__main__":
    unittest.main()
