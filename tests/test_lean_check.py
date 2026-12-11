"""Tests for bin/lean-check.

    python3 -m unittest tests.test_lean_check        (about 1 min; Lean cases skip without `lake`)

The Lean cases build a throwaway lake project (library `Demo`, no Mathlib) in a temporary folder,
using the toolchain in $LEAN_TOOLCHAIN_FOR_TESTS or elan's default. Each compile takes about a second.
"""
from __future__ import annotations

import importlib.machinery
import importlib.util
import os
import pathlib
import subprocess
import sys
import unittest

import shutil
import tempfile

REPO = pathlib.Path(__file__).resolve().parent.parent
LEAN_CHECK = REPO / "bin" / "lean-check"
HAVE_LAKE = shutil.which("lake") is not None
PROJECT = pathlib.Path(tempfile.mkdtemp(prefix="rh-lean-")).resolve() / "Demo"
LIB = PROJECT / "Demo"


def setUpModule():
    if not HAVE_LAKE:
        return
    LIB.mkdir(parents=True)
    (PROJECT / "lakefile.toml").write_text('name = "Demo"\ndefaultTargets = ["Demo"]\n\n[[lean_lib]]\nname = "Demo"\n')
    tc = os.environ.get("LEAN_TOOLCHAIN_FOR_TESTS")
    if tc:
        (PROJECT / "lean-toolchain").write_text(tc + "\n")
    (LIB / "Base.lean").write_text("theorem base_fact (n : Nat) : n + 0 = n := by simp\n")
    (PROJECT / "Demo.lean").write_text("import Demo.Base\n")
    r = subprocess.run(["lake", "build"], cwd=PROJECT, capture_output=True, text=True, timeout=900)
    if r.returncode:
        raise RuntimeError("lake build of the test project failed:\n" + r.stdout + r.stderr)


def tearDownModule():
    shutil.rmtree(PROJECT.parent, ignore_errors=True)


def load_module():
    loader = importlib.machinery.SourceFileLoader("lean_check", str(LEAN_CHECK))
    spec = importlib.util.spec_from_loader("lean_check", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def run(*args: str, cwd: pathlib.Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(LEAN_CHECK), *args], capture_output=True, text=True,
                          cwd=cwd or pathlib.Path("/"), timeout=900)


class TextScan(unittest.TestCase):
    """The comment/string stripper, without Lean."""

    @classmethod
    def setUpClass(cls):
        cls.m = load_module()

    def hits(self, src: str) -> list[str]:
        code = self.m.strip_comments_and_strings(src)
        return [m.group(1) for m in self.m.FORBIDDEN.finditer(code)]

    def test_plain(self):
        self.assertEqual(self.hits("theorem t : 1 = 1 := by sorry"), ["sorry"])
        self.assertEqual(self.hits("example : True := by admit"), ["admit"])
        self.assertEqual(self.hits("example : 2 < 3 := by native_decide"), ["native_decide"])

    def test_comments_and_strings(self):
        src = ('-- sorry\n/-- doc: no sorry here /- nested sorry -/ still comment admit -/\n'
               '/-! module doc: native_decide -/\n#eval "sorry -- not a comment"\n'
               "def c : Char := '\"'\ndef s : String := \"admit\"\ntheorem t : True := trivial\n")
        self.assertEqual(self.hits(src), [])

    def test_identifiers_are_not_hits(self):
        self.assertEqual(self.hits("theorem sorry_free : True := trivial\ndef h_admit := 1\n#check sorryAx"), [])

    def test_lean_import_keeps_line_numbers(self):
        src = "-- header\nimport Mathlib.Data.Nat.Basic\nimport Demo.Rank -- the rank\n\ntheorem t : True := trivial\n"
        out, note = self.m.add_lean_import(src)
        self.assertIsNone(note)
        self.assertEqual(out.count("\n"), src.count("\n"))
        self.assertEqual(out.splitlines()[2], "import Demo.Rank import Lean -- the rank")
        out, note = self.m.add_lean_import("theorem t : True := trivial\n")
        self.assertTrue(out.startswith("import Lean\ntheorem"))   # its own line: columns of line 1 unchanged
        self.assertIsNotNone(note)

    def test_line_numbers_survive(self):
        src = "/- a\nb\n-/\ntheorem t : True := by sorry\n"
        code = self.m.strip_comments_and_strings(src)
        self.assertEqual(code.count("\n"), src.count("\n"))
        self.assertIn("sorry", code.splitlines()[3])


@unittest.skipUnless(HAVE_LAKE, "lake not installed")
class LeanFiles(unittest.TestCase):
    """End-to-end runs on throw-away modules."""

    made: list[pathlib.Path] = []

    def module(self, name: str, body: str) -> pathlib.Path:
        p = LIB / f"_LeanCheckTest{name}.lean"
        p.write_text(body, encoding="utf-8")
        self.made.append(p)
        return p

    def tearDown(self):
        for p in self.made:
            p.unlink(missing_ok=True)
        self.made.clear()

    def test_clean_passes(self):
        p = self.module("Clean", "theorem lc_clean (n : Nat) : n + 0 = n := by simp\n"
                                 "theorem lc_clean2 (p : Prop) [Decidable p] : p ∨ ¬p := by\n"
                                 "  by_cases h : p <;> simp [h]\n")
        r = run(str(p))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("PASS", r.stdout)
        self.assertIn("lc_clean", r.stdout)

    def test_sorry_fails(self):
        p = self.module("Sorry", "theorem lc_sorry : 1 = 2 := by sorry\n")
        r = run(str(p))
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("sorryAx", r.stdout)
        self.assertIn("declaration uses", r.stdout)

    def test_custom_axiom_fails(self):
        p = self.module("Axiom", "axiom lcAx : 1 = 2\ntheorem lc_ax : 1 = 2 := lcAx\n")
        r = run(str(p))
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("lc_ax (theorem) uses lcAx", r.stdout)

    def test_native_decide_fails(self):
        p = self.module("Native", "theorem lc_nd : 10 < 20 := by native_decide\n")
        r = run(str(p))
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("native_decide", r.stdout)
        self.assertIn("lc_nd (theorem) uses", r.stdout)

    def test_sorry_in_comment_passes(self):
        p = self.module("Comment", '/-- Proved without sorry; see `admit` notes. -/\n'
                                   'theorem lc_doc : True := trivial -- no sorry, no native_decide\n'
                                   '/- nested /- sorry -/ comment -/\n'
                                   'def lc_msg : String := "sorry"\n')
        r = run(str(p))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_compile_error_fails(self):
        p = self.module("Error", "theorem lc_err : 1 = 2 := rfl\n")
        r = run(str(p))
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("error:", r.stdout)
        self.assertIn(":1:", r.stdout)  # the message points at the original file, line 1
        self.assertNotIn("lean-check-", r.stdout)  # no temporary path leaks

    def test_frozen_statement(self):
        """--frozen REF: the delivered theorem must have exactly the stated type (no weakening)."""
        ref = self.module("FrozenRef", "theorem lc_frozen (a b : Nat) (h : a ≤ b) : a < b + 1 := by\n  sorry\n")
        good = self.module("FrozenGood", "theorem lc_frozen (a b : Nat) (h : a ≤ b) : a < b + 1 := by\n  omega\n")
        weak = self.module("FrozenWeak", "theorem lc_frozen (a b : Nat) (h : a ≤ b) : a ≤ b + 1 := by\n  omega\n")
        renamed = self.module("FrozenMissing", "theorem lc_other (a b : Nat) (h : a ≤ b) : a < b + 1 := by\n  omega\n")
        r = run("--frozen", str(ref), str(good))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        r = run("--frozen", str(ref), str(weak))
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("statement of lc_frozen differs", r.stdout)
        r = run("--frozen", str(ref), str(renamed))
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("lc_frozen is missing", r.stdout)

    def test_stale_import_warning(self):
        """A project module edited after its last build is reported (the check used the old .olean)."""
        lc = load_module()
        probe = self.module("StaleProbe", "theorem lc_probe : True := trivial\n")
        self.assertEqual(lc.stale_imports(PROJECT, "import Demo._LeanCheckTestStaleProbe"),
                         ["Demo._LeanCheckTestStaleProbe"])           # never built
        self.assertEqual(lc.stale_imports(PROJECT, "import Demo.Base"), [])   # built and current

    def test_relative_path_and_brief(self):
        p = self.module("Rel", "theorem lc_rel : True := trivial\n")
        r = run("--brief", p.name, cwd=LIB)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertLessEqual(len(r.stdout.splitlines()), 20)

    def test_usage_errors(self):
        self.assertEqual(run().returncode, 2)
        self.assertEqual(run("/nonexistent/File.lean").returncode, 2)

    def test_built_module_passes(self):
        r = run(str(LIB / "Base.lean"))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("base_fact", r.stdout)

    def test_all(self):
        r = run("--all", cwd=PROJECT)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("PASS --all", r.stdout)

    def test_config_axioms_and_words(self):
        """research.toml [lean] can allow an extra axiom and forbid more words."""
        cfg = PROJECT.parent / "research.toml"
        cfg.write_text('[lean]\nproject = "Demo"\naxioms = ["propext", "Classical.choice", "Quot.sound", '
                       '"lcAllowed"]\nforbidden = ["sorry", "admit", "native_decide", "decide"]\n')
        try:
            ok = self.module("CfgAx", "axiom lcAllowed : 1 = 2\ntheorem lc_cfg : 1 = 2 := lcAllowed\n")
            r = run(str(ok), cwd=PROJECT)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            bad = self.module("CfgWord", "theorem lc_dec : 2 < 3 := by decide\n")
            r = run(str(bad), cwd=PROJECT)
            self.assertEqual(r.returncode, 1, r.stdout)
            self.assertIn("decide", r.stdout)
        finally:
            cfg.unlink()


if __name__ == "__main__":
    unittest.main()
