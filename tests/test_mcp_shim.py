"""Tests for tools/mcp-shim and tools/lean-lsp.

Run: python3 -m unittest tests.test_mcp_shim -v
The shim is exercised against a tiny fake stdio MCP server (no Lean needed): start, tools, call, a tool
error, the call log, and stop. LEAN_LSP_REAL=1 adds a real `lean-lsp goal` on a project module (about a
minute the first time: it starts lean-lsp-mcp and `lake serve`).
"""
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import textwrap
import unittest

TOOLS = pathlib.Path(__file__).resolve().parents[1]
SHIM = TOOLS / "bin" / "mcp-shim"

FAKE = textwrap.dedent(r'''
    import json, sys
    for line in sys.stdin:
        req = json.loads(line)
        mid, m = req.get("id"), req.get("method")
        if mid is None:
            continue
        if m == "initialize":
            out = {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}}, "serverInfo": {"name": "fake"}}
        elif m == "tools/list":
            out = {"tools": [{"name": "echo", "description": "echo the text back",
                              "inputSchema": {"type": "object", "properties": {"text": {"type": "string"}}}},
                             {"name": "fail", "description": "always an error", "inputSchema": {"type": "object"}}]}
        elif m == "tools/call":
            p = req["params"]
            if p["name"] == "echo":
                out = {"content": [{"type": "text", "text": "echo: " + p["arguments"].get("text", "")}]}
            elif p["name"] == "slow":
                import time; time.sleep(1.5)
                out = {"content": [{"type": "text", "text": "late"}]}
            else:
                out = {"content": [{"type": "text", "text": "boom"}], "isError": True}
        else:
            out = {}
        sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": mid, "result": out}) + "\n")
        sys.stdout.flush()
''')


class ShimTest(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="shim-", dir="/tmp"))   # short path: Unix sockets
        self.server = self.tmp / "fake_server.py"
        self.server.write_text(FAKE)
        self.env = dict(os.environ, MCP_SHIM_DIR=str(self.tmp / "s"), MCP_SHIM_LOG=str(self.tmp / "calls.jsonl"),
                        MCP_SHIM_TAG="t1")

    def shim(self, *args):
        return subprocess.run([sys.executable, str(SHIM), *args], capture_output=True, text=True, env=self.env,
                              timeout=60)

    def tearDown(self):
        self.shim("stop", "fake")

    def test_lifecycle(self):
        self.assertEqual(self.shim("status", "fake").returncode, 1)
        self.assertEqual(self.shim("call", "fake", "echo", "{}").returncode, 1)   # not running: clear error
        r = self.shim("start", "fake", "--", sys.executable, str(self.server))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("ready", r.stdout)
        self.assertIn("already running", self.shim("start", "fake", "--", sys.executable, str(self.server)).stdout)
        r = self.shim("tools", "fake")
        self.assertIn("echo(text)", r.stdout)
        r = self.shim("call", "fake", "echo", json.dumps({"text": "héllo"}))
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "echo: héllo"))
        r = self.shim("call", "fake", "fail")
        self.assertEqual(r.returncode, 1)
        log = [json.loads(l) for l in (self.tmp / "calls.jsonl").read_text().splitlines()]
        self.assertEqual([(x["tool"], x["tag"]) for x in log], [("echo", "t1"), ("fail", "t1")])
        # a caller that gives up before the reply must not take the server down (seen live on 2026-12-06)
        import socket
        c = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        c.connect(str(self.tmp / "s" / "fake.sock"))
        c.sendall((json.dumps({"method": "tools/call", "params": {"name": "slow", "arguments": {}}}) + "\n").encode())
        c.close()
        import time; time.sleep(2.5)
        self.assertEqual(self.shim("status", "fake").returncode, 0, "server died after a caller hung up")
        self.assertEqual(self.shim("call", "fake", "echo", '{"text": "still here"}').stdout.strip(), "echo: still here")
        self.assertEqual(self.shim("stop", "fake").returncode, 0)
        self.assertEqual(self.shim("status", "fake").returncode, 1)


def _toolchain() -> str:
    """$LEAN_TOOLCHAIN_FOR_TESTS, else the toolchain of the `lean` on PATH (elan's default)."""
    if os.environ.get("LEAN_TOOLCHAIN_FOR_TESTS"):
        return os.environ["LEAN_TOOLCHAIN_FOR_TESTS"]
    import re
    out = subprocess.run(["lean", "--version"], capture_output=True, text=True).stdout
    m = re.search(r"version (\d+\.\d+\.\d+(?:-rc\d+)?)", out)
    return f"leanprover/lean4:v{m.group(1)}" if m else "leanprover/lean4:stable"


@unittest.skipUnless(os.environ.get("LEAN_LSP_REAL"), "set LEAN_LSP_REAL=1 for a real lean-lsp goal query (~1 min)")
class LeanLspTest(unittest.TestCase):
    """A goal query through bin/lean-lsp on a throwaway lake project (core Lean only)."""

    def test_goal(self):
        import tempfile
        d = pathlib.Path(tempfile.mkdtemp(prefix="rh-lsp-")).resolve()
        proj = d / "Demo"
        (proj / "Demo").mkdir(parents=True)
        (d / "research.toml").write_text('[lean]\nproject = "Demo"\n')
        (proj / "lakefile.toml").write_text('name = "Demo"\ndefaultTargets = ["Demo"]\n\n[[lean_lib]]\nname = "Demo"\n')
        # lean-lsp-mcp only accepts a file inside a project with a lean-toolchain, as `lake new` writes
        (proj / "lean-toolchain").write_text(_toolchain() + "\n")
        f = proj / "Demo" / "Goal.lean"
        f.write_text("theorem g (a b : Nat) (h : a ≤ b) : a < b + 1 := by\n  omega\n")
        (proj / "Demo.lean").write_text("import Demo.Goal\n")
        subprocess.run(["lake", "build"], cwd=proj, capture_output=True, timeout=600)
        env = dict(os.environ, LEAN_LSP_SHIM="lean-lsp-test")
        try:
            r = subprocess.run([str(TOOLS / "bin" / "lean-lsp"), "goal", str(f), "2"], capture_output=True,
                               text=True, env=env, timeout=600, cwd=d)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("a ≤ b", r.stdout)
        finally:
            subprocess.run([str(TOOLS / "bin" / "lean-lsp"), "stop"], env=env, capture_output=True, cwd=d)


if __name__ == "__main__":
    unittest.main()
