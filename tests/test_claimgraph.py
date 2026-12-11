"""Tests for bin/claimgraph.

Each test builds a throwaway project in a temp dir: a research.toml with zero, one or two papers
(prefixes A and B), small LaTeX papers, a LEDGER.md, a Lean README and a fake Lean dump (passed with
--lean-json, or left in the claimgraph cache), so neither Lean nor Mathlib is needed. Paper numbers
come from hand-written .aux files in the cache (--no-build). RealBuildTest builds the papers with
paper-check and tectonic, and RealLeanTest runs lake on a small Lean project without Mathlib; each
skips when its tool is missing.

    python3 -m unittest tests.test_claimgraph -v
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
TOOL = REPO / "bin" / "claimgraph"

PREAMBLE = r"""
\documentclass{article}
\usepackage{amsmath,amsthm}
\newtheorem{theorem}{Theorem}[section]
\newtheorem{lemma}[theorem]{Lemma}
\newtheorem{conjecture}[theorem]{Conjecture}
\newtheorem{remark}[theorem]{Remark}
\newtheorem*{mainthm}{Theorem A}
"""

# Paper A. thm:main's proof cites Theorem 1.1 of paper B by number; the running text cites B as a whole.
A_V1 = PREAMBLE + r"""
\begin{document}
\begin{mainthm} Main result, see Theorem~\ref{thm:main}. \end{mainthm}
\section{One}\label{sec:one}
\begin{theorem}\label{thm:base} Base fact. \end{theorem}
\begin{lemma}\label{lem:step} Step. \end{lemma}
\begin{proof} By Theorem~\ref{thm:base}. % a comment with \ref{thm:zzz}
\end{proof}
\begin{theorem}[top]\label{thm:main} Top, using Lemma~\ref{lem:step}. \end{theorem}
\begin{proof} \begin{equation}\label{eq:x} x = 1 \end{equation} and \eqref{eq:x}, with Theorem~1.1 of
\cite{companion}. \end{proof}
\begin{remark} An unlabelled remark citing Theorem~\ref{thm:main}. \end{remark}
Running text mentions Theorem~\ref{thm:base}, and the companion paper \cite{companion}.
\section{Two}\label{sec:two}
\begin{lemma}\label{lem:lonely} Never referenced. \end{lemma}
\begin{thebibliography}{9}
\bibitem{companion} The companion paper.
\end{thebibliography}
\end{document}
"""

# v2 inserts a lemma before lem:step: lem:step and thm:main move up one; "Lemma 1.2" now names lem:new
A_V2 = A_V1.replace(r"\begin{lemma}\label{lem:step}",
                    r"\begin{lemma}\label{lem:new} Inserted. \end{lemma}" "\n" r"\begin{lemma}\label{lem:step}")

B_TEX = PREAMBLE + r"""
\begin{document}
\section{Companion}\label{sec:comp}
\begin{theorem}\label{thm:bfact} Companion fact. \end{theorem}
\end{document}
"""

AUX = {
    "v1": {"sec:one": "1", "thm:base": "1.1", "lem:step": "1.2", "thm:main": "1.3", "eq:x": "1.1", "sec:two": "2",
           "lem:lonely": "2.1"},
    "v2": {"sec:one": "1", "thm:base": "1.1", "lem:new": "1.2", "lem:step": "1.3", "thm:main": "1.4", "eq:x": "1.1",
           "sec:two": "2", "lem:lonely": "2.1"},
}
B_AUX = {"sec:comp": "1", "thm:bfact": "1.1"}

CONFIG_TWO = textwrap.dedent("""
    [project]
    name = "claimgraph test"

    [lean]
    project = "lean"
    library = "Toy"

    [papers]
    A = {dir = "paper/main", words = ['[Mm]ain\\s+paper'], cites = {companion = "B"}}
    B = {dir = "paper/companion", words = ['[Cc]ompanion(?:\\s+paper)?']}
""")
CONFIG_ONE = textwrap.dedent("""
    [lean]
    project = "lean"
    library = "Toy"

    [papers]
    A = {dir = "paper/main"}
""")
CONFIG_ZERO = textwrap.dedent("""
    [lean]
    project = "lean"
    library = "Toy"
""")
CONFIG_NO_LEAN = textwrap.dedent("""
    [papers]
    A = {dir = "paper/main"}
""")

LEDGER = textwrap.dedent("""
    # Claims ledger

    ## Section 1: toy

    | Claim | Status | Checked by |
    |---|---|---|
    | Lemma 1.2 (the step) | Proved | `toy/step.py` |
    | Theorem 1.3 (top) | Lean | `Main.main_thm`, `lemma_x` |
    | Results in `NOTES.md` §5 are not paper references | Proved | |
    | Same result in both papers: main paper Theorem A, companion Theorem 1.1 | Proved | |
""")
LEDGER_BROKEN_ROW = "| Theorem 4.4 (gone) | Proved | `Main.nonexistent` |\n"
LEDGER_ONE = textwrap.dedent("""
    # Claims ledger

    | Claim | Status | Checked by |
    |---|---|---|
    | Lemma 1.2 (the step) | Proved | `toy/step.py` |
    | Theorem 1.3 (top) | Lean | `Main.main_thm`, `lemma_x` |
""")

README = textwrap.dedent("""
    # Toy

    | File | Contents |
    |---|---|
    | `Main.lean` | The top result (A Theorem 1.3) |

    | Paper | Result | Lean |
    |---|---|---|
    | A | Theorem 1.3 | `Main.main_thm` |
    | A, B | A Theorem A = B Theorem 1.1 | `Main.lemma_x` |
""")

# The Lean library Toy (only compiled by RealLeanTest; the other tests read its docstrings)
LEAN_MAIN = textwrap.dedent("""
    namespace Toy.Main

    /-- A helper. -/
    theorem lemma_x : 1 + 1 = 2 := rfl

    /-- The top result, A Theorem 1.3. -/
    theorem main_thm : 1 + 1 = 2 ∧ True := ⟨lemma_x, trivial⟩

    theorem user : True := main_thm.2

    theorem extra : 2 + 2 = 4 := rfl

    def f (n : Nat) : Nat := match n with
      | 0 => 1
      | n + 1 => f n + 1

    end Toy.Main
""")
LAKEFILE = textwrap.dedent("""
    name = "toy"
    defaultTargets = ["Toy"]

    [[lean_lib]]
    name = "Toy"
""")

# what the Lean metaprogram reports for LEAN_MAIN (without the def)
LEAN = {"modules": {"Toy.Main": []},
        "consts": {"Toy.Main.main_thm": {"module": "Toy.Main", "kind": "theorem", "uses": ["Toy.Main.lemma_x"]},
                   "Toy.Main.lemma_x": {"module": "Toy.Main", "kind": "theorem", "uses": []},
                   "Toy.Main.user": {"module": "Toy.Main", "kind": "theorem", "uses": ["Toy.Main.main_thm"]},
                   "Toy.Main.extra": {"module": "Toy.Main", "kind": "theorem", "uses": []}}}


def aux_text(nums: dict) -> str:
    return "\n".join(f"\\newlabel{{{k}}}{{{{{v}}}{{1}}{{}}{{x.{v}}}{{}}}}" for k, v in nums.items()) + "\n"


def clean_env(**extra) -> dict:
    """The environment without RESEARCH_CONFIG and without the user's own rules file."""
    env = {k: v for k, v in os.environ.items() if k != "RESEARCH_CONFIG"}
    env["RESEARCH_RULES"] = os.path.join(tempfile.gettempdir(), "rh-test-no-such-rules.toml")
    env.update(extra)
    return env


class Tree:
    """A throwaway project. fake_aux: write .aux files into the claimgraph cache (used with --no-build).
    lean: "flag" passes the fake dump with --lean-json; "cache" leaves it in the cache as an older dump
    (read with --no-build); "real" leaves Lean to lake; None: no Lean folder at all."""

    def __init__(self, config=CONFIG_TWO, ledger=LEDGER, version="v1", fake_aux=True, lean="flag"):
        self.root = pathlib.Path(tempfile.mkdtemp(prefix="rh-cg-"))
        self.fake_aux = fake_aux
        self.cache = self.root / ".research" / "cache" / "claimgraph"
        self.pins = self.root / ".research" / "claimgraph.pins.json"
        (self.root / "research.toml").write_text(config)
        (self.root / "LEDGER.md").write_text(ledger)
        (self.root / "paper" / "main").mkdir(parents=True)
        (self.root / "paper" / "companion").mkdir(parents=True)
        (self.root / "paper" / "companion" / "main.tex").write_text(B_TEX)
        self.lean_json = None
        if lean:
            (self.root / "lean" / "Toy").mkdir(parents=True)
            (self.root / "lean" / "README.md").write_text(README)
            (self.root / "lean" / "Toy" / "Main.lean").write_text(LEAN_MAIN)
            (self.root / "lean" / "Toy.lean").write_text("import Toy.Main\n")
            (self.root / "lean" / "lakefile.toml").write_text(LAKEFILE)
        if lean == "flag":
            self.lean_json = self.root / "lean.json"
            self.lean_json.write_text(json.dumps(LEAN))
        elif lean == "cache":
            self.cache.mkdir(parents=True, exist_ok=True)
            (self.cache / "lean-older.json").write_text(json.dumps(LEAN))
        if fake_aux:
            d = self.cache / "build" / "B" / "build"
            d.mkdir(parents=True)
            (d / "main.aux").write_text(aux_text(B_AUX))
        self.set_version(version)

    def set_version(self, v):
        (self.root / "paper" / "main" / "main.tex").write_text(A_V1 if v == "v1" else A_V2)
        if self.fake_aux:
            d = self.cache / "build" / "A" / "build"
            d.mkdir(parents=True, exist_ok=True)
            (d / "main.aux").write_text(aux_text(AUX[v]))

    def edit_ledger(self, old, new):
        p = self.root / "LEDGER.md"
        p.write_text(p.read_text().replace(old, new))

    def update_refs(self):
        """Bring the ledger, README and docstring up to date with v2 (Lemma 1.2 -> 1.3, Theorem 1.3 -> 1.4)."""
        self.edit_ledger("| Lemma 1.2 (the step)", "| Lemma 1.3 (the step)")
        self.edit_ledger("| Theorem 1.3 (top)", "| Theorem 1.4 (top)")
        for p in (self.root / "lean" / "README.md", self.root / "lean" / "Toy" / "Main.lean"):
            if p.exists():
                p.write_text(p.read_text().replace("Theorem 1.3", "Theorem 1.4"))

    def run(self, *args, build=False, cwd=None, env=None):
        base = [sys.executable, str(TOOL)]
        if not build:
            base.append("--no-build")
        if self.lean_json:
            base += ["--lean-json", str(self.lean_json)]
        return subprocess.run(base + list(args), capture_output=True, text=True, timeout=300,
                              cwd=str(cwd or self.root), env=env or clean_env())

    def json(self, *args):
        r = self.run(*args, "--json")
        if r.returncode != 0:
            raise AssertionError(f"{args}: exit {r.returncode}\n{r.stdout}\n{r.stderr}")
        return json.loads(r.stdout)

    def drop(self):
        shutil.rmtree(self.root, ignore_errors=True)


class ClaimgraphTest(unittest.TestCase):
    def tree(self, **kw) -> Tree:
        t = Tree(**kw)
        self.addCleanup(t.drop)
        return t

    def test_impact_and_deps(self):
        t = self.tree()
        d = t.json("impact", "thm:base")
        self.assertEqual(d["x"], ["A:thm:base"])
        for want in ("A:lem:step", "A:thm:main", "lean:Toy.Main.main_thm", "lean:Toy.Main.user"):
            self.assertIn(want, d["impact"])
        self.assertTrue(any(x.startswith("LEDGER.md:L") for x in d["rows"]), d["rows"])
        self.assertTrue(any(x.startswith("lean/README.md:L") for x in d["rows"]), d["rows"])
        self.assertTrue(any(x.startswith("A:@remark-") for x in d["impact"]), "the unlabelled remark rests on thm:main")
        self.assertIn("A:sec:one", d["mentioned_in"])
        d = t.json("deps", "thm:main")
        self.assertTrue({"A:lem:step", "A:thm:base", "B:thm:bfact"} <= set(d["deps"]), d["deps"])
        self.assertIn("lean:Toy.Main.main_thm", d["formalised_by"])
        self.assertNotIn("A:thm:zzz", json.dumps(d), "a \\ref in a comment is ignored")
        self.assertIn("A:thm:main", t.json("deps", "eq:x")["deps"], "an equation rests on the proof it sits in")
        # the numbered citation of B makes thm:main rest on B's theorem
        self.assertIn("A:thm:main", t.json("impact", "thm:bfact")["impact"])
        # human-readable output
        r = t.run("impact", "lem:step")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("A paper", r.stdout)
        self.assertIn("A Theorem 1.3 [top]", r.stdout)
        self.assertIn("Toy.Main.main_thm", r.stdout)

    def test_names(self):
        t = self.tree()
        for x, want in (("A 1.2", "A:lem:step"), ("A Theorem 1.3", "A:thm:main"), ("a lemma 1.2", "A:lem:step"),
                        ("A:thm:base", "A:thm:base"), ("thm:main", "A:thm:main"), ("B 1.1", "B:thm:bfact"),
                        ("A (1.1)", "A:eq:x"), ("Main.main_thm", "lean:Toy.Main.main_thm"),
                        ("main_thm", "lean:Toy.Main.main_thm")):
            self.assertEqual(t.json("impact", x)["x"], [want], x)
        r = t.run("impact", "no:such")
        self.assertEqual(r.returncode, 1)
        self.assertIn("nothing called", r.stderr)

    def test_word_forms_and_equivalence(self):
        t = self.tree()
        # "companion Theorem 1.1" in the ledger is B 1.1, not A 1.1
        line = 1 + LEDGER.splitlines().index(next(x for x in LEDGER.splitlines() if "companion Theorem" in x))
        self.assertIn(f"<- [checks] LEDGER.md:{line} ", t.run("show", "thm:bfact").stdout)
        self.assertNotIn(f"LEDGER.md:{line} ", t.run("show", "thm:base").stdout)
        # the README's "A Theorem A = B Theorem 1.1" makes the two the same claim
        self.assertTrue(any(x.startswith("A:@theorem") for x in t.json("impact", "B 1.1")["impact"]))
        r = t.run("show", "sec:one")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("[prose] Paper B", r.stdout)

    def test_check_clean(self):
        t = self.tree()
        r = t.run("check")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("Drift: none", r.stdout)
        self.assertIn("Lean names: all found", r.stdout)
        self.assertIn("not pinned yet", r.stdout)
        self.assertNotIn("Section 5", r.stdout, "NOTES.md §5 is not a paper reference")
        self.assertIn("lem:lonely", r.stdout)                        # label never referenced
        self.assertIn("Toy.Main (2): extra, user", r.stdout)        # Lean theorems used by no claim
        d = t.json("check")
        self.assertEqual(d["drift"], [])
        self.assertEqual(d["lean_names"], [])
        self.assertGreaterEqual(d["references_checked"], 5)

    def test_check_flags_missing_number_and_lean_name(self):
        t = self.tree(ledger=LEDGER + LEDGER_BROKEN_ROW)
        r = t.run("check")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertRegex(r.stdout, r"LEDGER\.md:\d+: cites A Theorem 4\.4 .*which does not exist")
        self.assertIn("`Main.nonexistent` not found", r.stdout)

    def test_renumbering_is_flagged_then_accepted(self):
        t = self.tree(version="v1")
        r = t.run("check", "--accept")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(t.pins.is_file(), "pins go to R/.research/claimgraph.pins.json by default")
        pins = json.loads(t.pins.read_text())
        step_key = next(k for k, v in pins.items() if v["id"] == "A:lem:step")
        self.assertTrue(any(v["id"] == "B:thm:bfact" and "::cite::" in k for k, v in pins.items()), pins)
        r = t.run("check")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertNotIn("When accepted", r.stdout)
        self.assertNotIn("not pinned yet", r.stdout)

        # a lemma is inserted; the ledger still says "Lemma 1.2" and "Theorem 1.3"
        t.set_version("v2")
        r = t.run("check")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertRegex(r.stdout, r"LEDGER\.md:\d+: cites A Lemma 1\.2\. When accepted .* A:lem:step .*now A Lemma 1\.3")
        self.assertIn("1.2 now names A:lem:new", r.stdout)
        # "Theorem 1.3" now names a lemma: a kind mismatch even without pins
        self.assertRegex(r.stdout, r"LEDGER\.md:\d+: cites A Theorem 1\.3 .*but A 1\.3 is now A Lemma 1\.3")
        # unlabelled results and the citation of B keep their identity when the text around them moves
        self.assertNotIn("Theorem A. When accepted", r.stdout)
        self.assertNotIn("B Theorem 1.1. When accepted", r.stdout)
        # impact goes through labels, not numbers
        self.assertIn("A:thm:main", t.json("impact", "lem:step")["impact"])

        # --accept does not re-pin a drifted reference, so it stays flagged
        r = t.run("check", "--accept")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertEqual(json.loads(t.pins.read_text())[step_key]["id"], "A:lem:step")
        # --accept --force re-pins it (the kind mismatch is still drift)
        r = t.run("check", "--accept", "--force")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertEqual(json.loads(t.pins.read_text())[step_key]["id"], "A:lem:new")
        self.assertNotIn("When accepted", t.run("check").stdout)

        # the ledger, README and docstring are brought up to date: no drift, and --accept pins the new reading
        t.update_refs()
        r = t.run("check", "--accept")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("pinned", r.stdout)
        pins = json.loads(t.pins.read_text())
        self.assertNotIn(step_key, pins, "pins of references that are gone are dropped")
        self.assertTrue(any(v["id"] == "A:lem:step" and v["number"] == "1.3" for v in pins.values()), pins)
        r = t.run("check")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("Drift: none", r.stdout)

    def test_pins_option(self):
        t = self.tree()
        other = t.root / "elsewhere" / "pins.json"
        r = t.run("check", "--accept", "--pins", str(other))
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertTrue(other.is_file())
        self.assertFalse(t.pins.exists())

    def test_one_paper(self):
        t = self.tree(config=CONFIG_ONE, ledger=LEDGER_ONE)
        r = t.run("check")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("Drift: none", r.stdout)
        self.assertEqual(t.json("impact", "A 1.2")["x"], ["A:lem:step"])
        # B is not configured: its folder is not read and \cite{companion} is not a cross-paper link
        d = t.json("deps", "thm:main")
        self.assertFalse(any(x.startswith(("B:", "paper:B")) for x in d["deps"]), d)
        self.assertIn("A:thm:base", d["deps"])

    def test_zero_papers(self):
        t = self.tree(config=CONFIG_ZERO)
        r = t.run("check")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("0 paper references", r.stdout)
        self.assertIn("0 labels", r.stdout)
        self.assertIn("Lean names: all found", r.stdout)
        d = t.json("impact", "lemma_x")
        self.assertEqual(d["x"], ["lean:Toy.Main.lemma_x"])
        self.assertIn("lean:Toy.Main.main_thm", d["impact"])
        self.assertTrue(any(x.startswith("LEDGER.md:L") for x in d["rows"]), d["rows"])
        exported = t.json("export")
        self.assertFalse(any(n.get("type") == "label" for n in exported["nodes"].values()))

    def test_no_lean(self):
        t = self.tree(config=CONFIG_NO_LEAN, ledger=LEDGER_ONE, lean=None)
        r = t.run("check")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("0 Lean names cited", r.stdout)
        self.assertIn("0 Lean constants", r.stdout)
        self.assertNotIn("note: Lean", r.stdout)
        d = t.json("impact", "lem:step")
        self.assertIn("A:thm:main", d["impact"])
        self.assertTrue(any(x.startswith("LEDGER.md:L") for x in d["rows"]), d["rows"])

    def test_configured_lean_project_and_docstrings(self):
        # no --lean-json: the [lean] project is used, and with --no-build its cached (older) dump
        t = self.tree(lean="cache")
        r = t.run("check")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("note: Lean: using an older dump (--no-build)", r.stdout)
        self.assertIn("4 Lean constants", r.stdout)
        self.assertIn("doc:Main.main_thm", t.json("impact", "thm:main")["rows"])
        # the docstring's "A Theorem 1.3" is drift-checked like a ledger reference
        t.set_version("v2")
        r = t.run("check")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertRegex(r.stdout, r"lean/Toy/Main\.lean:\d+: cites A Theorem 1\.3\b.*but A 1\.3 is now A Lemma 1\.3")

    def test_root_option(self):
        t = self.tree()
        elsewhere = tempfile.mkdtemp(prefix="rh-cg-cwd-")
        self.addCleanup(shutil.rmtree, elsewhere, True)
        r = t.run("--root", str(t.root / "paper"), "impact", "thm:base", "--json", cwd=elsewhere,
                  env=clean_env(RESEARCH_CONFIG=os.path.join(elsewhere, "missing.toml")))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["x"], ["A:thm:base"])
        r = t.run("impact", "thm:base", cwd=elsewhere, env=clean_env(RESEARCH_CONFIG=str(t.root / "research.toml")))
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_no_config_is_an_error(self):
        empty = tempfile.mkdtemp(prefix="rh-cg-empty-")
        self.addCleanup(shutil.rmtree, empty, True)
        missing = os.path.join(empty, "research.toml")
        r = subprocess.run([sys.executable, str(TOOL), "check"], capture_output=True, text=True, timeout=60,
                           cwd=empty, env=clean_env(RESEARCH_CONFIG=missing))
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("no research.toml", r.stderr)
        self.assertEqual(r.stdout, "")

    def test_bad_papers_config_is_an_error(self):
        bad_cite = CONFIG_TWO.replace('cites = {companion = "B"}', 'cites = {companion = "Z"}')
        bad_word = CONFIG_TWO.replace("['[Mm]ain\\s+paper']", "['([Mm]ain)']")
        self.assertNotEqual(bad_word, CONFIG_TWO)
        for config, want in ((bad_cite, "not a paper in [papers]"), (bad_word, "capturing group")):
            t = self.tree(config=config)
            r = t.run("check")
            self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
            self.assertIn(want, r.stderr)


@unittest.skipUnless(shutil.which("tectonic"), "tectonic is not installed")
class RealBuildTest(unittest.TestCase):
    """Numbers from real paper-check builds instead of hand-written .aux files."""

    def test_renumbering_with_real_builds(self):
        t = Tree(fake_aux=False)
        self.addCleanup(t.drop)
        r = t.run("check", "--accept", build=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("note:", r.stdout)          # clean builds; counted numbers agree with the .aux
        self.assertTrue((t.cache / "build" / "A" / "build" / "main.aux").is_file())
        self.assertEqual(t.json("impact", "A Theorem 1.3")["x"], ["A:thm:main"])
        t.set_version("v2")
        r = t.run("check", build=True)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("1.2 now names A:lem:new", r.stdout)
        t.update_refs()
        r = t.run("check", "--accept", build=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


@unittest.skipUnless(shutil.which("lake"), "lake is not installed")
class RealLeanTest(unittest.TestCase):
    """The Lean metaprogram on a real (Mathlib-free) project; a few seconds with a toolchain installed."""

    def test_lean_dump(self):
        t = Tree(config=CONFIG_ZERO, lean="real", fake_aux=False)
        self.addCleanup(t.drop)
        r = t.run("check", build=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("note: Lean", r.stdout)
        self.assertEqual(len(list(t.cache.glob("lean-*.json"))), 1)
        d = t.json("export")
        consts = {n["label"] for n in d["nodes"].values() if n.get("type") == "lean"}
        self.assertEqual(consts, {"Toy.Main.lemma_x", "Toy.Main.main_thm", "Toy.Main.user", "Toy.Main.extra",
                                  "Toy.Main.f"}, "auxiliary constants such as match_1 are collapsed")
        self.assertIn(["lean:Toy.Main.main_thm", "lean:Toy.Main.lemma_x", "uses"], d["edges"])
        self.assertIn(["mod:Toy", "mod:Toy.Main", "imports"], d["edges"])
        self.assertIn("lean:Toy.Main.user", t.json("impact", "lemma_x")["impact"])


if __name__ == "__main__":
    unittest.main()
