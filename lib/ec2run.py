#!/usr/bin/env python3
"""ec2run: one research machine on EC2.

    ec2run up NAME --type c7g.16xlarge [--spot] [--hours 4]
    ec2run push NAME LOCAL_DIR [REMOTE_DIR] [--exclude PATTERN ...]
    ec2run exec NAME [--bg] -- COMMAND ...
    ec2run pull NAME REMOTE_DIR LOCAL_DIR
    ec2run extend NAME HOURS
    ec2run ssh NAME
    ec2run down NAME
    ec2run ls

Uses the `aws` CLI with the current AWS_PROFILE (rjob sets it from research.toml's
[compute].aws_profile). Every machine is tagged purpose=research and powers itself off after
--hours; power-off terminates it, so a forgotten machine stops billing on its own.
Machines run Amazon Linux 2023 with uv and Python 3.13 (`uv run --python 3.13 ...`).
SSH is open only to this machine's current public address.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import shlex
import subprocess
import sys
import tempfile
import time
import urllib.request

REGION = os.environ.get("EC2RUN_REGION", "us-east-1")
STATE = pathlib.Path.home() / ".ec2run"
KEY = pathlib.Path.home() / ".ssh" / "ec2run_ed25519"
KEYNAME = "ec2run-ed25519"
SG_NAME = "ec2run-ssh"
USER = "ec2-user"
AMI_PARAM = {
    "arm64": "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-arm64",
    "x86_64": "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64",
}
USER_DATA = """#!/bin/bash
shutdown -h +{minutes}
dnf install -y python3-pip rsync tmux git htop >/var/log/ec2run-setup.log 2>&1
pip3 install uv >>/var/log/ec2run-setup.log 2>&1
sudo -u {user} -i uv python install 3.13 >>/var/log/ec2run-setup.log 2>&1
touch /var/tmp/ec2run-ready
"""


def aws(*args: str, out: bool = True):
    cmd = ["aws", "--region", REGION, *args]
    if out:
        cmd += ["--output", "json"]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"aws {' '.join(args[:2])} failed: {r.stderr.strip()}")
    return json.loads(r.stdout) if out and r.stdout.strip() else None


def ssh_base(ip: str) -> list[str]:
    return ["ssh", "-i", str(KEY), "-o", "StrictHostKeyChecking=accept-new",
            "-o", f"UserKnownHostsFile={STATE / 'known_hosts'}", "-o", "ConnectTimeout=10",
            "-o", "ServerAliveInterval=30", "-o", "LogLevel=ERROR", f"{USER}@{ip}"]


def rsync_ssh() -> str:
    return (f"ssh -i {shlex.quote(str(KEY))} -o StrictHostKeyChecking=accept-new "
            f"-o UserKnownHostsFile={shlex.quote(str(STATE / 'known_hosts'))} -o LogLevel=ERROR")


def load(name: str) -> dict:
    p = STATE / f"{name}.json"
    if not p.exists():
        sys.exit(f"no machine called {name} (see `ls`)")
    return json.loads(p.read_text())


def ensure_key() -> None:
    if not KEY.exists():
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "ec2run", "-f", str(KEY)], check=True)
    have = aws("ec2", "describe-key-pairs", "--filters", f"Name=key-name,Values={KEYNAME}")["KeyPairs"]
    if not have:
        aws("ec2", "import-key-pair", "--key-name", KEYNAME, "--public-key-material", f"fileb://{KEY}.pub")


def ensure_sg() -> str:
    vpc = aws("ec2", "describe-vpcs", "--filters", "Name=isDefault,Values=true")["Vpcs"][0]["VpcId"]
    found = aws("ec2", "describe-security-groups", "--filters", f"Name=group-name,Values={SG_NAME}",
                f"Name=vpc-id,Values={vpc}")["SecurityGroups"]
    if found:
        sg = found[0]["GroupId"]
        old = found[0].get("IpPermissions", [])
    else:
        sg = aws("ec2", "create-security-group", "--group-name", SG_NAME, "--vpc-id", vpc,
                 "--description", "ec2run: SSH from the owner's machine only")["GroupId"]
        old = []
    ip = urllib.request.urlopen("https://checkip.amazonaws.com", timeout=10).read().decode().strip()
    want = f"{ip}/32"
    cidrs = [r["CidrIp"] for p in old for r in p.get("IpRanges", [])]
    if cidrs != [want]:
        if old:
            aws("ec2", "revoke-security-group-ingress", "--group-id", sg, "--ip-permissions", json.dumps(old), out=False)
        aws("ec2", "authorize-security-group-ingress", "--group-id", sg, "--protocol", "tcp",
            "--port", "22", "--cidr", want, out=False)
    return sg


def cmd_up(a) -> None:
    STATE.mkdir(exist_ok=True)
    if (STATE / f"{a.name}.json").exists():
        sys.exit(f"{a.name} already exists; `down` it first or pick another name")
    arch = aws("ec2", "describe-instance-types", "--instance-types", a.type)["InstanceTypes"][0][
        "ProcessorInfo"]["SupportedArchitectures"]
    arch = "arm64" if "arm64" in arch else "x86_64"
    ami = aws("ssm", "get-parameter", "--name", AMI_PARAM[arch])["Parameter"]["Value"]
    ensure_key()
    sg = ensure_sg()
    with tempfile.NamedTemporaryFile("w", suffix=".sh", delete=False) as f:
        f.write(USER_DATA.format(minutes=int(a.hours * 60), user=USER))
        ud = f.name
    args = ["ec2", "run-instances", "--image-id", ami, "--instance-type", a.type, "--key-name", KEYNAME,
            "--security-group-ids", sg, "--instance-initiated-shutdown-behavior", "terminate",
            "--metadata-options", "HttpTokens=required",
            "--block-device-mappings",
            f"DeviceName=/dev/xvda,Ebs={{VolumeSize={a.disk},VolumeType=gp3,DeleteOnTermination=true}}",
            "--tag-specifications",
            f"ResourceType=instance,Tags=[{{Key=Name,Value=ec2run-{a.name}}},{{Key=purpose,Value=research}}]",
            "--user-data", f"file://{ud}"]
    if a.spot:
        args += ["--instance-market-options",
                 "MarketType=spot,SpotOptions={SpotInstanceType=one-time,InstanceInterruptionBehavior=terminate}"]
    iid = aws(*args)["Instances"][0]["InstanceId"]
    os.unlink(ud)
    print(f"{a.name}: {iid} ({a.type}, {'spot' if a.spot else 'on-demand'}, off after {a.hours} h); waiting")
    aws("ec2", "wait", "instance-running", "--instance-ids", iid, out=False)
    ip = aws("ec2", "describe-instances", "--instance-ids", iid)["Reservations"][0]["Instances"][0]["PublicIpAddress"]
    (STATE / f"{a.name}.json").write_text(json.dumps({"id": iid, "ip": ip, "type": a.type, "spot": a.spot,
                                                      "until": time.time() + a.hours * 3600}))
    for _ in range(60):
        r = subprocess.run(ssh_base(ip) + ["test -f /var/tmp/ec2run-ready"], capture_output=True)
        if r.returncode == 0:
            print(f"{a.name}: ready at {ip}")
            return
        time.sleep(10)
    sys.exit(f"{a.name}: running at {ip} but setup not finished after 10 min; see /var/log/ec2run-setup.log")


def cmd_push(a) -> None:
    m = load(a.name)
    remote = a.remote or pathlib.Path(a.local.rstrip("/")).name
    ex = [x for p in a.exclude for x in ("--exclude", p)]
    subprocess.run(["rsync", "-az", *ex, "-e", rsync_ssh(), a.local.rstrip("/") + "/",
                    f"{USER}@{m['ip']}:{remote}/"], check=True)
    print(f"pushed {a.local} -> {a.name}:~/{remote}")


def cmd_pull(a) -> None:
    m = load(a.name)
    pathlib.Path(a.local).mkdir(parents=True, exist_ok=True)
    subprocess.run(["rsync", "-az", "-e", rsync_ssh(), f"{USER}@{m['ip']}:{a.remote.rstrip('/')}/",
                    a.local.rstrip("/") + "/"], check=True)
    print(f"pulled {a.name}:~/{a.remote} -> {a.local}")


def cmd_exec(a) -> None:
    m = load(a.name)
    cmd = " ".join(shlex.quote(c) for c in a.command)
    if a.bg:
        log = f"ec2run-{int(time.time())}.log"
        cmd = f"nohup bash -lc {shlex.quote(cmd)} > {log} 2>&1 < /dev/null & echo started, log ~/{log}"
    sys.exit(subprocess.run(ssh_base(m["ip"]) + [cmd]).returncode)


def cmd_extend(a) -> None:
    m = load(a.name)
    subprocess.run(ssh_base(m["ip"]) + [f"sudo shutdown -c; sudo shutdown -h +{int(a.hours * 60)}"], check=True)
    m["until"] = time.time() + a.hours * 3600
    (STATE / f"{a.name}.json").write_text(json.dumps(m))
    print(f"{a.name}: now powers off in {a.hours} h")


def cmd_ssh(a) -> None:
    os.execvp("ssh", ssh_base(load(a.name)["ip"]))


def cmd_down(a) -> None:
    m = load(a.name)
    aws("ec2", "terminate-instances", "--instance-ids", m["id"])
    (STATE / f"{a.name}.json").unlink()
    print(f"{a.name}: {m['id']} terminating")


def cmd_ls(a) -> None:
    res = aws("ec2", "describe-instances", "--filters", "Name=tag:purpose,Values=research",
              "Name=instance-state-name,Values=pending,running,stopping")["Reservations"]
    rows = [i for r in res for i in r["Instances"]]
    if not rows:
        print("no research machines running")
    for i in rows:
        name = next((t["Value"] for t in i.get("Tags", []) if t["Key"] == "Name"), "?")
        print(f"{name}\t{i['InstanceId']}\t{i['InstanceType']}\t{i['State']['Name']}\t{i.get('PublicIpAddress', '-')}"
              f"\t{i.get('InstanceLifecycle', 'on-demand')}")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    s = p.add_subparsers(dest="cmd", required=True)
    u = s.add_parser("up"); u.add_argument("name"); u.add_argument("--type", default="c7g.16xlarge")
    u.add_argument("--spot", action="store_true"); u.add_argument("--hours", type=float, default=4.0)
    u.add_argument("--disk", type=int, default=40)
    ps = s.add_parser("push"); ps.add_argument("name"); ps.add_argument("local"); ps.add_argument("remote", nargs="?")
    ps.add_argument("--exclude", action="append", default=[])
    pl = s.add_parser("pull"); pl.add_argument("name"); pl.add_argument("remote"); pl.add_argument("local")
    e = s.add_parser("exec"); e.add_argument("name"); e.add_argument("--bg", action="store_true")
    e.add_argument("command", nargs=argparse.REMAINDER)
    x = s.add_parser("extend"); x.add_argument("name"); x.add_argument("hours", type=float)
    sh = s.add_parser("ssh"); sh.add_argument("name")
    d = s.add_parser("down"); d.add_argument("name")
    s.add_parser("ls")
    a = p.parse_args()
    if a.cmd == "exec" and a.command[:1] == ["--"]:
        a.command = a.command[1:]
    {"up": cmd_up, "push": cmd_push, "pull": cmd_pull, "exec": cmd_exec, "extend": cmd_extend,
     "ssh": cmd_ssh, "down": cmd_down, "ls": cmd_ls}[a.cmd](a)


if __name__ == "__main__":
    main()
