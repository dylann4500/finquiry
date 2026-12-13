"""Offline tests for bin/rjob.

Run: python3 -m unittest tests.test_rjob -v

What is covered without AWS:
- the SigV4 presigner against botocore (needs `uv`; skipped otherwise), with and without a token;
- the on-machine runner (run.sh) end to end against a local fake S3 that accepts PUTs: status
  'running' then 'done', the exit code, the outputs tarball, the log, and the power-off call;
- the job state machine (reconcile) and the spend ledger, with the AWS calls replaced;
- credential-failure classification, and that `fetch` refuses unsafe tar members.
The real end-to-end check is a 2-minute job on EC2 (see docs/compute.md).
"""
import datetime as dt
import http.server
import importlib.util
import io
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import unittest

RJOB = os.environ.get("RJOB_PATH", str(pathlib.Path(__file__).resolve().parents[1] / "bin" / "rjob"))
SCRATCH = tempfile.mkdtemp(prefix="rjob-test-")
os.environ["RJOB_HOME"] = os.path.join(SCRATCH, "home")
os.environ["RJOB_BUCKET"] = "research-jobs-test"


def load():
    import importlib.machinery
    loader = importlib.machinery.SourceFileLoader("rjob", RJOB)
    spec = importlib.util.spec_from_loader("rjob", loader)
    m = importlib.util.module_from_spec(spec)
    loader.exec_module(m)
    m.ec2run.STATE = pathlib.Path(SCRATCH) / "ec2run"
    return m


rjob = load()
def _bash4():
    """A bash >= 4 (globstar, assoc arrays), as on the machines; macOS /bin/bash is 3.2, Linux's is fine."""
    for path in ("/opt/homebrew/bin:/usr/local/bin", None):
        b = shutil.which("bash", path=path)
        if b:
            r = subprocess.run([b, "-c", "echo ${BASH_VERSINFO[0]}"], capture_output=True, text=True)
            if r.stdout.strip().isdigit() and int(r.stdout) >= 4:
                return b
    return None


BASH = _bash4()


class PutStore(http.server.BaseHTTPRequestHandler):
    store: dict = {}
    order: list = []

    def do_PUT(self):
        n = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(n)
        PutStore.store.setdefault(self.path, []).append(body)
        PutStore.order.append(self.path)
        self.send_response(200)
        self.end_headers()

    def log_message(self, *a):
        pass


class PresignTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which("uv"), "uv not installed")
    def test_matches_botocore(self):
        ref = os.path.join(SCRATCH, "presign_ref.py")
        pathlib.Path(ref).write_text(
            "import datetime, sys\nfrom unittest import mock\nimport botocore.session\n"
            "from botocore.config import Config\n"
            "fixed = datetime.datetime(2026, 12, 6, 12, 34, 56, tzinfo=datetime.timezone.utc)\n"
            "s = botocore.session.get_session()\n"
            "s.set_credentials('AKIDEXAMPLE', 'wJalrXUtnFEMI/K7MDENG+bPxRfiCYEXAMPLEKEY', sys.argv[1] or None)\n"
            "c = s.create_client('s3', region_name='us-east-1', config=Config(signature_version='s3v4', "
            "s3={'addressing_style': 'virtual'}))\n"
            "class F(datetime.datetime):\n"
            "    @classmethod\n    def utcnow(cls): return fixed.replace(tzinfo=None)\n"
            "    @classmethod\n    def now(cls, tz=None): return fixed if tz else fixed.replace(tzinfo=None)\n"
            "with mock.patch('botocore.auth.datetime.datetime', F):\n"
            "    print(c.generate_presigned_url('put_object', Params={'Bucket': 'research-jobs-123456789012', "
            "'Key': 'jobs/t1-20261206T123456Z/out put+x.tar.gz'}, ExpiresIn=9000))\n")
        for tok in ("", "FwoGZXIvYXdzEXAMPLE/TOKEN+with=chars"):
            env = {k: v for k, v in os.environ.items() if not k.startswith("AWS_")}  # no profile on CI machines
            r = subprocess.run(["uv", "run", "-q", "--with", "boto3", "python", ref, tok], capture_output=True,
                               text=True, timeout=300, env=env)
            self.assertEqual(r.returncode, 0, r.stderr)
            want = r.stdout.strip().splitlines()[-1]
            creds = {"AccessKeyId": "AKIDEXAMPLE", "SecretAccessKey": "wJalrXUtnFEMI/K7MDENG+bPxRfiCYEXAMPLEKEY"}
            if tok:
                creds["SessionToken"] = tok
            got = rjob.presign_put("research-jobs-123456789012", "jobs/t1-20261206T123456Z/out put+x.tar.gz", 9000,
                                   creds, now=dt.datetime(2026, 12, 6, 12, 34, 56, tzinfo=dt.timezone.utc))
            split = lambda u: (u.split("?")[0], sorted(u.split("?")[1].split("&")))
            self.assertEqual(split(got), split(want))   # same host, path, parameters and signature


class RunnerTest(unittest.TestCase):
    @unittest.skipUnless(BASH, "needs bash >= 4 (brew install bash); macOS /bin/bash is 3.2")
    def test_runner_end_to_end(self):
        srv = http.server.HTTPServer(("127.0.0.1", 0), PutStore)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        port = srv.server_address[1]
        home = pathlib.Path(tempfile.mkdtemp(prefix="rjob-home-", dir=SCRATCH))
        (home / "work" / "sub").mkdir(parents=True)
        j = home / "rjob"
        j.mkdir()
        (j / "run.sh").write_text(rjob.RUNNER)
        (j / "name").write_text("t1")
        (j / "cmd").write_text("mkdir -p out/deep && echo result > out/deep/a.txt && echo hello-log && "
                               "echo keep > sub/b.json && exit 3\n")
        (j / "setup").write_text("")
        (j / "outputs").write_text("out/**/*\nout/**/*.txt\nsub/*.json\nmissing/*.x\n")  # dirs and repeats too
        for k in ("status", "outputs", "log"):
            (j / f"url_{k}").write_text(f"http://127.0.0.1:{port}/{k}")
        fakebin = home / "bin"
        fakebin.mkdir()
        (fakebin / "sudo").write_text(f"#!/bin/sh\necho \"$@\" > {home}/shutdown-called\n")
        (fakebin / "bash").symlink_to(BASH)
        os.chmod(fakebin / "sudo", 0o755)
        env = dict(os.environ, HOME=str(home), PATH=f"{fakebin}:{os.environ['PATH']}", COPYFILE_DISABLE="1")
        r = subprocess.run([BASH, str(j / "run.sh")], env=env, capture_output=True, text=True, timeout=120)
        srv.shutdown()
        srv.server_close()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((home / "shutdown-called").read_text().strip(), "shutdown -h now")
        st = [json.loads(b) for b in PutStore.store["/status"]]
        self.assertEqual(st[0]["state"], "running")
        self.assertEqual(st[-1]["state"], "done")
        self.assertEqual(st[-1]["exit_code"], 3)
        self.assertEqual(st[-1]["outputs"], 2)
        self.assertEqual(PutStore.order[-1], "/status")       # status last: done implies outputs uploaded
        self.assertIn(b"hello-log", PutStore.store["/log"][-1])
        with tarfile.open(fileobj=io.BytesIO(PutStore.store["/outputs"][-1])) as t:
            self.assertEqual(sorted(t.getnames()), ["out/deep/a.txt", "sub/b.json"])


class ReconcileTest(unittest.TestCase):
    def setUp(self):
        self.home = pathlib.Path(tempfile.mkdtemp(prefix="rh-", dir=SCRATCH))
        rjob.HOME, rjob.JOBS, rjob.LEDGER = self.home, self.home / "jobs", self.home / "spend.csv"
        self.terminated = []
        rjob.aws_raw = lambda *a, **k: (self.terminated.append(a[3]) if a[:2] == ("ec2", "terminate-instances") else None,
                                        0, {}, "")[1:]
        self.inst = {"state": "running"}
        self.remote = None
        rjob.instance_info = lambda iid: dict(self.inst)
        rjob.remote_status = lambda job: self.remote

    def job(self, **kw):
        j = {"name": "t1", "instance_id": "i-1", "type": "c7g.large", "spot": False, "hours": 1.0,
             "launched": time.time() - 1800, "bucket": "b", "prefix": "jobs/t1", "price": 0.0725,
             "state": "running", "logged_end": False}
        j.update(kw)
        rjob.save_job(j)
        return j

    def iso(self, t):
        return dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def test_states_and_ledger(self):
        j = self.job()
        self.assertEqual(rjob.reconcile(j)["state"], "starting")
        self.remote = {"state": "running", "start": self.iso(time.time() - 1700)}
        self.assertEqual(rjob.reconcile(j)["state"], "running")
        self.assertEqual(rjob.ledger_rows(), [])
        end = time.time() - 60
        self.remote = {"state": "done", "exit_code": 0, "start": self.iso(end - 1000), "end": self.iso(end)}
        self.inst = {"state": "terminated"}
        j = rjob.reconcile(j)
        self.assertEqual(j["state"], "done")
        rows = rjob.ledger_rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["event"], "end")
        hours = float(rows[0]["hours"])
        self.assertAlmostEqual(hours, (end - j["launched"]) / 3600 + 0.03, places=2)
        self.assertAlmostEqual(float(rows[0]["est_cost_usd"]), 0.0725 * hours, places=3)
        rjob.reconcile(j)
        self.assertEqual(len(rjob.ledger_rows()), 1, "end row written once")
        self.assertEqual(self.terminated, [])

    def test_settled_jobs_make_no_aws_calls(self):
        # `rjob status` reconciles every job on record; a settled one must not cost an S3 and an EC2 call each
        end = time.time() - 60
        self.remote = {"state": "done", "exit_code": 0, "start": self.iso(end - 100), "end": self.iso(end)}
        self.inst = {"state": "terminated"}
        j = rjob.reconcile(self.job(name="old"))
        self.assertEqual((j["state"], j["instance_state"], j["logged_end"]), ("done", "terminated", True))
        calls = []
        rjob.instance_info = lambda iid: calls.append("ec2") or dict(self.inst)
        rjob.remote_status = lambda job: calls.append("s3") or self.remote
        self.assertEqual(rjob.reconcile(rjob.load_job("old"))["state"], "done")
        self.assertEqual(calls, [])
        # a finished job whose machine is still up is not settled: it is checked (and powered off) as before
        j = rjob.reconcile(self.job(name="up", instance_id="i-up", state="done", logged_end=True,
                                    instance_state="running"))
        self.assertEqual(calls, ["s3", "ec2"])

    def test_two_waiters_log_one_end_row(self):
        # two rjob processes reconcile the same finished job, each holding a stale copy (seen live on 2026-12-06)
        j = self.job(name="dup")
        stale_a, stale_b = dict(j), dict(j)
        end = time.time() - 30
        self.remote = {"state": "done", "exit_code": 0, "start": self.iso(end - 100), "end": self.iso(end)}
        self.inst = {"state": "terminated"}
        rjob.reconcile(stale_a)
        rjob.reconcile(stale_b)
        self.assertEqual([r["job"] for r in rjob.ledger_rows() if r["event"] == "end"], ["dup"])

    def test_lost_and_power_off_enforcement(self):
        self.inst = {"state": "gone"}
        j = rjob.reconcile(self.job(name="lost1"))
        self.assertEqual(j["state"], "lost")
        self.assertIn("lost", rjob.ledger_rows()[-1]["note"])
        # done long ago but the machine is still up: rjob terminates it
        self.inst = {"state": "running"}
        self.remote = {"state": "done", "exit_code": 1, "start": self.iso(time.time() - 3000),
                       "end": self.iso(time.time() - rjob.GRACE_S - 30)}
        rjob.reconcile(self.job(name="stuck", instance_id="i-stuck"))
        self.assertIn("i-stuck", self.terminated)
        # past its --hours timer and still running: rjob terminates it
        self.remote = None
        rjob.reconcile(self.job(name="late", instance_id="i-late", launched=time.time() - 2 * 3600))
        self.assertIn("i-late", self.terminated)

    def test_spend_json(self):
        rjob.ledger_append({"ts_utc": "2026-12-06T10:00:00Z", "event": "launch", "job": "a", "instance_id": "i-a",
                            "instance_type": "c7g.large", "market": "on-demand", "price_usd_per_h": 0.0725,
                            "hours": 1, "est_cost_usd": 0.0725})
        rjob.ledger_append({"ts_utc": "2026-12-06T10:30:00Z", "event": "end", "job": "a", "instance_id": "i-a",
                            "instance_type": "c7g.large", "market": "on-demand", "price_usd_per_h": 0.0725,
                            "hours": 0.5, "est_cost_usd": 0.03625, "note": "done"})
        out = io.StringIO()
        sys_stdout, sys.stdout = sys.stdout, out
        try:
            rjob.cmd_spend(type("A", (), {"json": True, "actual": False})())
        finally:
            sys.stdout = sys_stdout
        res = json.loads(out.getvalue())
        self.assertAlmostEqual(res["total_est_usd"], 0.0363, places=3)
        self.assertEqual(res["jobs"][0]["state"], "done")


class MiscTest(unittest.TestCase):
    def test_credential_errors_are_classified(self):
        for e in ("The config profile (research) could not be found",
                  "An error occurred (ExpiredToken) when calling the DescribeInstances operation",
                  "An error occurred (InvalidClientTokenId) when calling the GetCallerIdentity operation",
                  "Unable to locate credentials. You can configure credentials by running \"aws configure\"."):
            self.assertEqual(rjob.classify_failure(e), rjob.EXIT_CREDS, e)
        self.assertEqual(rjob.classify_failure("Could not connect to the endpoint URL"), rjob.EXIT_AWS)

    def test_missing_profile_exits_3(self):
        env = dict(os.environ, AWS_PROFILE="no-such-profile-rjob-test")
        r = subprocess.run([sys.executable, "-I", RJOB, "status"], env=env, capture_output=True, text=True)
        if not os.environ.get("RJOB_HOME"):
            pass
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertIn("Stop and report", r.stderr)

    def test_fetch_skips_unsafe_members(self):
        rj = load()  # a private copy: this test replaces module functions
        home = pathlib.Path(tempfile.mkdtemp(prefix="rf-", dir=SCRATCH))
        rj.HOME, rj.JOBS, rj.LEDGER = home, home / "jobs", home / "spend.csv"
        src = home / "evil.tar.gz"
        with tarfile.open(src, "w:gz") as t:
            for name, data in (("ok/x.txt", b"fine"), ("../escape.txt", b"bad")):
                ti = tarfile.TarInfo(name)
                ti.size = len(data)
                t.addfile(ti, io.BytesIO(data))
            ln = tarfile.TarInfo("link")
            ln.type, ln.linkname = tarfile.SYMTYPE, "/etc/passwd"
            t.addfile(ln)
        rj.save_job({"name": "f1", "instance_id": "i-f", "type": "c7g.large", "spot": False, "hours": 1,
                       "launched": time.time(), "bucket": "b", "prefix": "p", "state": "done", "logged_end": True,
                       "remote": {"exit_code": 0}})
        rj.require_creds = lambda: {"Account": "1", "Arn": "arn:aws:iam::1:user/x"}
        rj.reconcile = lambda job: job

        def fake_get(key, dest=None):
            if key.endswith("outputs.tar.gz"):
                shutil.copy(src, dest)
            else:
                pathlib.Path(dest).write_text("{}")
            return b""
        rj.s3_get = fake_get
        out = home / "out"
        rj.cmd_fetch(type("A", (), {"name": "f1", "local": str(out)})())
        self.assertEqual((out / "ok" / "x.txt").read_text(), "fine")
        self.assertFalse((home / "escape.txt").exists())
        self.assertFalse((out / "link").exists())


if __name__ == "__main__":
    unittest.main()
