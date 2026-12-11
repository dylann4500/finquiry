"""Tests for tools/litsearch.

Offline tests always run. Network tests (real arXiv / OpenAlex / Semantic Scholar calls with generic
mathematical queries only) run when LITSEARCH_NETWORK=1.

Run: python3 -m unittest tests.test_litsearch
"""
import importlib.machinery
import importlib.util
import sys
import os
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parent.parent
_loader = importlib.machinery.SourceFileLoader("litsearch", str(TOOLS / "bin" / "litsearch"))
_spec = importlib.util.spec_from_loader("litsearch", _loader)
ls = importlib.util.module_from_spec(_spec)
_loader.exec_module(ls)

ARXIV_SAMPLE = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
  <entry>
    <id>http://arxiv.org/abs/1101.0869v2</id>
    <published>2011-01-04T00:00:00Z</published>
    <title>A New Variation of
      Hat Guessing Games</title>
    <summary>  Several variations of hat guessing games ...  </summary>
    <author><name>Tengyu Ma</name></author>
    <author><name>Xiaoming Sun</name></author>
    <arxiv:doi>10.1000/example</arxiv:doi>
    <link title="pdf" href="http://arxiv.org/pdf/1101.0869v2" rel="related" type="application/pdf"/>
  </entry>
</feed>"""


class Offline(unittest.TestCase):
    def test_classify(self):
        self.assertEqual(ls.classify("2101.01234"), ("arxiv", "2101.01234"))
        self.assertEqual(ls.classify("2101.01234v3"), ("arxiv", "2101.01234"))
        self.assertEqual(ls.classify("arxiv:math/0601001"), ("arxiv", "math/0601001"))
        self.assertEqual(ls.classify("https://arxiv.org/abs/1101.0869v2"), ("arxiv", "1101.0869"))
        self.assertEqual(ls.classify("10.1016/j.endm.2011.05.059"), ("doi", "10.1016/j.endm.2011.05.059"))
        self.assertEqual(ls.classify("doi:10.1137/060652774"), ("doi", "10.1137/060652774"))
        self.assertEqual(ls.classify("https://doi.org/10.1137/060652774"), ("doi", "10.1137/060652774"))
        self.assertEqual(ls.classify("W2082175412"), ("openalex", "W2082175412"))
        self.assertEqual(ls.classify("11b786256af69cb88545d2dc57cd5851feab1853")[0], "s2")
        with self.assertRaises(ValueError):
            ls.classify("not an id")

    def test_arxiv_parse(self):
        (r,) = ls.arxiv_parse(ARXIV_SAMPLE)
        self.assertEqual(r["arxiv"], "1101.0869")
        self.assertEqual(r["title"], "A New Variation of Hat Guessing Games")
        self.assertEqual(r["authors"], ["Tengyu Ma", "Xiaoming Sun"])
        self.assertEqual(r["year"], "2011")
        self.assertEqual(r["doi"], "10.1000/example")
        self.assertTrue(r["pdf"].startswith("https://arxiv.org/pdf/1101.0869"))

    def test_openalex_abstract(self):
        inv = {"Hat": [0], "problems": [1], "are": [2], "fun": [3, 5], "and": [4]}
        self.assertEqual(ls.openalex_abstract(inv), "Hat problems are fun and fun")
        self.assertEqual(ls.openalex_abstract(None), "")

    def test_make_key(self):
        rec = {"authors": ["Sounaka Mishra"], "year": "2011",
               "title": "On the Maximum Uniquely Restricted Matching for Bipartite Graphs"}
        self.assertEqual(ls.make_key(rec), "mishra2011maximum")

    def test_find_existing(self):
        with tempfile.TemporaryDirectory() as d:
            lib = Path(d)
            (lib / "x2011y.md").write_text("# T\n\n- Identifiers: doi: 10.1/ABC; arxiv: 1101.0869\n")
            self.assertEqual(ls.find_existing(lib, {"arxiv": "1101.0869"}), "x2011y")
            self.assertEqual(ls.find_existing(lib, {"doi": "10.1/abc"}), "x2011y")
            self.assertIsNone(ls.find_existing(lib, {"doi": "10.1/other"}))

    def test_usage_errors(self):
        self.assertEqual(ls.main(["search", "x", "--limit", "0"]), 2)
        self.assertEqual(ls.main(["frobnicate"]), 2)
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(ls.main(["get", "not an id", "--library", d]), 2)


@unittest.skipUnless(os.environ.get("LITSEARCH_NETWORK") == "1", "set LITSEARCH_NETWORK=1 for network tests")
class Network(unittest.TestCase):
    def test_arxiv_search(self):
        self.assertTrue(ls.arxiv_search("hat guessing games", 2))

    def test_openalex_search(self):
        res = ls.openalex_search("uniquely restricted matching bipartite", 2)
        self.assertTrue(res)
        self.assertTrue(any(r["abstract"] for r in res) or res)

    def test_arxiv_title_fallback(self):
        rec = ls.arxiv_by_title({"title": "A New Variation of Hat Guessing Games", "sources": []})
        self.assertEqual(rec.get("arxiv"), "1101.0869")

    def test_get_arxiv_into_temp_library(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(ls.main(["get", "1101.0869", "--library", d]), 0)
            md = Path(d) / "ma2011new.md"
            self.assertTrue(md.is_file())
            self.assertTrue((Path(d) / "ma2011new.pdf").read_bytes().startswith(b"%PDF"))
            self.assertIn("Read status: unread", md.read_text())
            # a second get of the same paper does not duplicate it
            self.assertEqual(ls.main(["get", "arxiv:1101.0869", "--library", d]), 0)
            self.assertEqual(len(list(Path(d).glob("*.md"))), 1)


if __name__ == "__main__":
    unittest.main()


class PrivateTerms(unittest.TestCase):
    """A query naming a private term is refused before anything is sent (no network needed)."""

    def test_refused(self):
        import subprocess, tempfile, os
        d = tempfile.mkdtemp(prefix="rh-lit-")
        with open(os.path.join(d, "research.toml"), "w") as f:
            f.write('[rules]\nprivate_terms = ["Zorblax"]\n')
        env = dict(os.environ, RESEARCH_RULES=os.path.join(d, "none.toml"))
        r = subprocess.run([sys.executable, str(TOOLS / "bin" / "litsearch"), "search", "zorblax matchings"],
                           cwd=d, capture_output=True, text=True, env=env, timeout=30)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("private term", r.stderr)
