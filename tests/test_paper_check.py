"""Tests for tools/paper-check on small synthetic papers (needs tectonic; poppler optional).

Run: python3 -m unittest tests.test_paper_check
"""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parent.parent
SCRIPT = TOOLS / "bin" / "paper-check"

CLEAN_MAIN = r"""\documentclass{article}
\begin{document}
\section{Intro}\label{sec:intro}
Section~\ref{sec:intro} cites \cite{alpha} and \cite[Thm.~2]{beta,gamma}.
\input{body}
\begin{thebibliography}{9}
\bibitem{alpha} A. Author, \emph{One}, 2001.
\bibitem{beta} B. Author, \emph{Two}, 2002.
\bibitem{gamma} C. Author, \emph{Three}, 2003.
\end{thebibliography}
\end{document}
"""
CLEAN_BODY = "\\section{Body}\nPlain text with no problems.\n% \\cite{commented_out} must be ignored\n"


def make_paper(root: Path, main: str, body: str = CLEAN_BODY) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "main.tex").write_text(main)
    (root / "body.tex").write_text(body)
    return root


def run(*args):
    r = subprocess.run([sys.executable, "-I", str(SCRIPT), *map(str, args)], capture_output=True, text=True,
                       timeout=600)
    return r


@unittest.skipUnless(shutil.which("tectonic"), "tectonic not installed")
class PaperCheck(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def check(self, paper: Path, *extra):
        out = self.d / f"out-{paper.name}"
        r = run(paper, "--out", out, "--json", *extra)
        report = json.loads(r.stdout) if r.stdout.strip().startswith("{") else None
        return r, report, out

    def test_clean_paper(self):
        paper = make_paper(self.d / "clean", CLEAN_MAIN)
        before = sorted(p.name for p in paper.iterdir())
        r, rep, out = self.check(paper, "--pages", "1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(rep["ok"])
        self.assertEqual(rep["overfull"], [])
        self.assertEqual(rep["undefined_refs"], [])
        self.assertEqual(rep["bibliography"]["missing_bibitems"], [])
        self.assertEqual(rep["bibliography"]["uncited_bibitems"], [])
        self.assertEqual(rep["bibliography"]["n_cited"], 3)
        self.assertTrue(Path(rep["text"]).read_text().strip())
        self.assertEqual(len(rep["page_images"]), 1)
        self.assertTrue(Path(rep["page_images"][0]).stat().st_size > 1000)
        # nothing is written into the paper folder without --install
        self.assertEqual(sorted(p.name for p in paper.iterdir()), before)

    def test_undefined_reference(self):
        paper = make_paper(self.d / "badref", CLEAN_MAIN.replace(r"\ref{sec:intro}", r"\ref{sec:nowhere}"))
        r, rep, _ = self.check(paper)
        self.assertEqual(r.returncode, 1)
        self.assertEqual([x["key"] for x in rep["undefined_refs"]], ["sec:nowhere"])
        self.assertIn("1 undefined reference(s)", rep["failures"])

    def test_missing_bibitem(self):
        paper = make_paper(self.d / "missing", CLEAN_MAIN.replace(r"\cite{alpha}", r"\cite{alpha,delta}"))
        r, rep, _ = self.check(paper)
        self.assertEqual(r.returncode, 1)
        self.assertEqual([x["key"] for x in rep["bibliography"]["missing_bibitems"]], ["delta"])
        self.assertEqual([x["key"] for x in rep["undefined_cites"]], ["delta"])

    def test_uncited_bibitem_fails_only_with_strict(self):
        main = CLEAN_MAIN.replace(r"\end{thebibliography}", "\\bibitem{omega} Z. Author, \\emph{Never}, 1999.\n"
                                                           r"\end{thebibliography}")
        paper = make_paper(self.d / "uncited", main)
        r, rep, _ = self.check(paper)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertEqual([x["key"] for x in rep["bibliography"]["uncited_bibitems"]], ["omega"])
        r, rep, _ = self.check(paper, "--strict")
        self.assertEqual(r.returncode, 1)

    def test_overfull_box_in_input_file(self):
        body = ("\\section{Body}\nA long line: "
                "\\hbox{Supercalifragilisticexpialidocious-Supercalifragilisticexpialidocious-"
                "Supercalifragilisticexpialidocious}.\n\n")
        paper = make_paper(self.d / "overfull", CLEAN_MAIN, body)
        r, rep, _ = self.check(paper)
        self.assertEqual(r.returncode, 0, r.stdout)  # overfull alone is a warning
        self.assertEqual(len(rep["overfull"]), 1)
        box = rep["overfull"][0]
        self.assertEqual(box["file"], "body.tex")
        self.assertGreater(box["pt"], 100)
        r, rep, _ = self.check(paper, "--strict")
        self.assertEqual(r.returncode, 1)

    def test_build_failure(self):
        paper = make_paper(self.d / "broken", CLEAN_MAIN.replace(r"\section{Intro}", r"\nosuchmacro"))
        r, rep, _ = self.check(paper)
        self.assertEqual(r.returncode, 1)
        self.assertFalse(rep["build_ok"])
        self.assertTrue(any("Undefined control sequence" in e for e in rep["build_errors"]))

    def test_install_copies_pdf(self):
        paper = make_paper(self.d / "inst", CLEAN_MAIN)
        r, rep, _ = self.check(paper, "--install")
        self.assertEqual(r.returncode, 0)
        self.assertTrue((paper / "main.pdf").is_file())

    def test_brief_is_short(self):
        paper = make_paper(self.d / "brief", CLEAN_MAIN.replace(r"\ref{sec:intro}", r"\ref{a} \ref{b} \ref{c} \ref{d}"))
        r = run(paper, "--out", self.d / "out-brief", "--brief", "--pages", "1")
        self.assertEqual(r.returncode, 1)
        self.assertLessEqual(len(r.stdout.strip().splitlines()), 20)

    def test_usage_errors(self):
        self.assertEqual(run(self.d / "nowhere").returncode, 2)
        paper = make_paper(self.d / "usage", CLEAN_MAIN)
        self.assertEqual(run(paper, "--pages", "3-1").returncode, 2)
        self.assertEqual(run(paper, "--out", paper / "inside").returncode, 2)


if __name__ == "__main__":
    unittest.main()
