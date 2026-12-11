"""Tests for lib/rh/config.py (runs on Python 3.9+).

    python3 -m unittest tests.test_config -v
"""
import os
import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "lib"))
from rh.config import ConfigError, find_config, load  # noqa: E402


class ConfigTest(unittest.TestCase):
    def setUp(self):
        self.d = pathlib.Path(tempfile.mkdtemp(prefix="rh-cfg-")).resolve()
        self.env = {k: os.environ.pop(k) for k in ("RESEARCH_CONFIG", "RESEARCH_RULES") if k in os.environ}
        os.environ["RESEARCH_RULES"] = str(self.d / "no-rules.toml")

    def tearDown(self):
        os.environ.pop("RESEARCH_CONFIG", None)
        os.environ.pop("RESEARCH_RULES", None)
        os.environ.update(self.env)

    def write(self, text, where="research.toml"):
        p = self.d / where
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        return p

    def test_no_file_gives_defaults(self):
        cfg = load(self.d)
        self.assertIsNone(cfg.file)
        self.assertIsNone(cfg.root)
        self.assertTrue(cfg.rules["no_push"])
        self.assertIsNone(cfg.path("queue"))
        with self.assertRaises(ConfigError):
            load(self.d, require=True)

    def test_found_from_a_subfolder_and_paths(self):
        self.write('[project]\nroot = "research"\n\n[state]\nledger = "claims/LEDGER.md"\n\n'
                   '[lean]\nproject = "lean/Demo"\n')
        sub = self.d / "research" / "deep" / "er"
        sub.mkdir(parents=True)
        cfg = load(sub)
        self.assertEqual(cfg.file, self.d / "research.toml")
        self.assertEqual(cfg.root, self.d / "research")
        self.assertEqual(cfg.path("queue"), self.d / "research" / "QUEUE.md")
        self.assertEqual(cfg.path("ledger"), self.d / "research" / "claims" / "LEDGER.md")
        self.assertEqual(cfg.path("lean"), self.d / "research" / "lean" / "Demo")
        self.assertEqual(cfg.lean_library(), "Demo")
        self.assertEqual(cfg.cache_dir("x"), self.d / "research" / ".research" / "cache" / "x")

    def test_env_override(self):
        other = self.write('[project]\nname = "other"\n', "elsewhere/research.toml")
        os.environ["RESEARCH_CONFIG"] = str(other)
        self.assertEqual(find_config(self.d), other)
        self.assertEqual(load(self.d).project["name"], "other")

    def test_unknown_section_key_and_type(self):
        for text, msg in (("[projekt]\n", "unknown section"), ("[rules]\nseald = []\n", "unknown key rules.seald"),
                          ('[rules]\nsealed = "data"\n', "rules.sealed should be a list"),
                          ("[loop]\nrun_hours = true\n", "loop.run_hours"),
                          ("[papers.A]\nwords = []\n", "papers.A needs dir"),
                          ("[rules\n", "research.toml")):
            with self.subTest(text=text):
                self.write(text)
                with self.assertRaises(ConfigError) as e:
                    load(self.d)
                self.assertIn(msg, str(e.exception))

    def test_numbers_accept_int_for_float(self):
        self.write("[loop]\nrun_hours = 2\n")
        self.assertEqual(load(self.d).loop["run_hours"], 2)

    def test_user_rules_add_and_only_tighten(self):
        self.write('[rules]\nsealed = ["data/a"]\nno_push = false\n')
        rules = self.write('[rules]\nsealed = ["data/b", "data/a"]\nprivate_terms = ["Zorblax"]\nno_merge = false\n',
                           "user/rules.toml")
        os.environ["RESEARCH_RULES"] = str(rules)
        cfg = load(self.d)
        self.assertEqual(cfg.rules["sealed"], ["data/a", "data/b"])
        self.assertEqual(cfg.rules["private_terms"], ["Zorblax"])
        self.assertFalse(cfg.rules["no_push"])      # the project switched it off; the user file did not switch it on
        self.assertTrue(cfg.rules["no_merge"])      # the user file cannot switch a protection off
        self.assertEqual(cfg.rules_file, rules)

    def test_user_rules_only_rules_table(self):
        rules = self.write('[lean]\nproject = "x"\n', "user/rules.toml")
        os.environ["RESEARCH_RULES"] = str(rules)
        with self.assertRaises(ConfigError):
            load(self.d)

    def test_describe_rules(self):
        self.write('[rules]\nsealed = ["data/held"]\nprivate_terms = ["Zorblax"]\nnotes = ["Ask before using GPUs."]\n'
                   '\n[lean]\nproject = "lean"\n')
        text = "\n".join(load(self.d).describe_rules())
        for want in ("data/held/", "'Zorblax'", "Ask before using GPUs.", "never push", "`sorry`", "Honesty"):
            self.assertIn(want, text)

    def test_papers(self):
        self.write('[papers.A]\ndir = "paper/a"\n\n[papers.B]\ndir = "paper/b"\nwords = ["[Ss]equel"]\n'
                   'cites = {N1 = "A"}\n')
        cfg = load(self.d)
        self.assertEqual(list(cfg.papers), ["A", "B"])
        self.assertEqual(cfg.paper_dirs()["B"], self.d / "paper" / "b")

    def test_branch_filter(self):
        self.write('[project]\nbranches = ["research", "loop/*"]\n')
        cfg = load(self.d)
        self.assertTrue(cfg.branch_ok("loop/P1-2026"))
        self.assertFalse(cfg.branch_ok("main"))


if __name__ == "__main__":
    unittest.main()
