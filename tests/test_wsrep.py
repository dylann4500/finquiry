"""Tests for bin/wsrep.  Run: python3 -m unittest tests.test_wsrep"""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parent.parent
import importlib.machinery, importlib.util  # noqa: E401
_l = importlib.machinery.SourceFileLoader("wsrep", str(TOOLS / "bin" / "wsrep"))
wsrep = importlib.util.module_from_spec(importlib.util.spec_from_loader("wsrep", _l))
_l.exec_module(wsrep)

SCRIPT = TOOLS / "bin" / "wsrep"


def run(*args):
    return subprocess.run([sys.executable, "-I", str(SCRIPT), *map(str, args)], capture_output=True, text=True)


class WsrepFunction(unittest.TestCase):
    def test_whitespace_and_newlines(self):
        s = "We show that\n  the largest   probability\tof success equals"
        out = wsrep.wsrep(s, "the largest probability of success", "the optimum")
        self.assertEqual(out, "We show that\n  the optimum equals")

    def test_count_assertion(self):
        with self.assertRaises(AssertionError):
            wsrep.wsrep("a b a b", "a b", "c")  # two matches, count=1
        self.assertEqual(wsrep.wsrep("a b a  b", "a b", "c", count=2), "c c")

    def test_backslashes_survive(self):
        new = r"Theorem~\ref{thm:arb} and \\ line \1 \g<0> $\frac{1}{2}$"
        out = wsrep.wsrep("see the theorem below", "the theorem", new)
        self.assertEqual(out, "see " + new + " below")

    def test_regex_metacharacters_in_old(self):
        s = r"value $p(1-p)^{n}$ here [sic]."
        out = wsrep.wsrep(s, r"$p(1-p)^{n}$ here [sic].", "X")
        self.assertEqual(out, "value X")


class WsrepCli(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)
        self.f = self.d / "x.tex"
        self.f.write_text("Proposition 7.1 holds\nwhen  $\\eta > 0$.\nProposition 7.1 again.\n")

    def tearDown(self):
        self.tmp.cleanup()

    def test_replaces_with_files(self):
        (self.d / "old.txt").write_text("holds when $\\eta > 0$.\n")
        (self.d / "new.txt").write_text("holds when $\\eta \\ge 0$ (see \\S\\ref{sec:x}).\n")
        r = run(self.f, "--old-file", self.d / "old.txt", "--new-file", self.d / "new.txt")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("1 match", r.stdout)
        self.assertEqual(self.f.read_text(),
                         "Proposition 7.1 holds when $\\eta \\ge 0$ (see \\S\\ref{sec:x}).\nProposition 7.1 again.\n")

    def test_count_mismatch_refuses_to_write(self):
        before = self.f.read_text()
        r = run(self.f, "--old", "Proposition 7.1", "--new", "Proposition 7.2")
        self.assertEqual(r.returncode, 1)
        self.assertIn("2 match(es)", r.stdout)
        self.assertEqual(self.f.read_text(), before)
        r = run(self.f, "--old", "Proposition 7.1", "--new", "Proposition 7.2", "--count", "2")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(self.f.read_text().count("Proposition 7.2"), 2)

    def test_no_match(self):
        before = self.f.read_text()
        r = run(self.f, "--old", "not present", "--new", "x")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.f.read_text(), before)

    def test_dry_run_writes_nothing(self):
        before = self.f.read_text()
        r = run(self.f, "--old", "holds when", "--new", "fails when", "--dry-run")
        self.assertEqual(r.returncode, 0)
        self.assertIn("dry run", r.stdout)
        self.assertEqual(self.f.read_text(), before)

    def test_usage_errors(self):
        self.assertEqual(run(self.f, "--old", "x").returncode, 2)          # no --new
        self.assertEqual(run(self.d / "missing.tex", "--old", "a", "--new", "b").returncode, 2)
        self.assertEqual(run(self.f, "--old", "   ", "--new", "b").returncode, 2)


if __name__ == "__main__":
    unittest.main()
