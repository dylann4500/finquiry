# Cloud compute: rjob and ec2run

`rjob` runs a batch job on an EC2 machine that cleans up after itself, so an agent can start a long computation
and move on without babysitting a machine. `ec2run` is the lower-level tool it is built on (one interactive
machine: up, push, exec, pull, down).

Both are optional. Nothing in the harness needs AWS; `rjob` is enabled by setting `[compute].aws_profile`.

## Setup (once)

1. **An IAM user for agents, never root.** Create a user (for example `research-agent`), attach the policy in
   [aws-research-agent-policy.json](aws-research-agent-policy.json) after replacing `ACCOUNT_ID` with your
   account id, and create an access key for it. The policy allows launching only machines tagged
   `purpose=research` from CPU instance families (c, m, r, t3, t4g; no GPUs) with IMDSv2, stopping and
   terminating only those machines, reading and writing one S3 bucket (`research-jobs-<account id>`), and reading
   cost data. It grants no IAM permissions. It is written for us-east-1 and the default bucket name: for another
   region or bucket, edit the ARNs.
2. **A named profile**: `aws configure --profile research` with that key. `rjob` refuses root credentials and
   never asks for them.
3. **research.toml**:

   ```toml
   [compute]
   aws_profile = "research"
   region = "us-east-1"
   bucket = ""            # default research-jobs-<account id>
   ```
4. `rjob init` creates the bucket, an SSH key and a security group that admits SSH only from your current address.
5. `research-doctor --online` checks that the profile works and is not root.

The research context tells every agent whether `rjob` is available and which profile it uses. On a credential
problem `rjob` exits with code 3, and its usage text tells agents to report it to you instead of retrying.

## Running a job

```bash
rjob submit --name sweep1 --type c7g.16xlarge --spot --hours 3 \
    --dir problems/q-P4/compute --cmd "uv run --python 3.13 sweep.py --n 60" \
    --outputs 'out/*.json' --outputs 'out/*.log'
rjob wait sweep1            # as ONE background command: Claude Code notifies when it exits
rjob fetch sweep1 problems/q-P4/compute/results
rjob spend                  # the spend ledger
```

What happens:

- the machine is tagged `purpose=research` and `rjob=<name>`; `--dir` is copied to `~/work` and the command
  starts detached;
- when the command exits, the machine uploads `outputs.tar.gz`, `job.log` and `status.json` (exit code, times)
  to `s3://<bucket>/jobs/<name>-<stamp>/` through presigned URLs, then powers off, which terminates it;
- whatever happens, the machine powers off after `--hours`; `rjob status` and `rjob wait` also terminate a machine
  still running ten minutes after its job ended;
- every launch and termination is appended to `~/.rjob/spend.csv` with the instance type, hours and an estimated
  cost; `rjob spend --actual` adds Cost Explorer's figures (they lag by about a day).

Exit codes of `wait` and `status`: 0 succeeded, 1 the job failed, 4 the machine was lost without a status (spot
reclaim, timer, crash), 3 credentials missing, expired or root, 5 AWS unreachable, 6 wait timed out, 2 usage.

## Checking it end to end

The unit tests (`tests/test_rjob.py`) cover the bookkeeping without AWS. The real check is a two-minute job:

```bash
mkdir -p /tmp/rjob-smoke && echo 'print(sum(range(10**7)))' > /tmp/rjob-smoke/s.py
rjob submit --name smoke --type t4g.small --hours 1 --dir /tmp/rjob-smoke \
    --cmd "python3 s.py > out.txt" --outputs out.txt
rjob wait smoke && rjob fetch smoke /tmp/rjob-smoke/result && cat /tmp/rjob-smoke/result/out.txt
rjob spend
```

Afterwards, `aws ec2 describe-instances --filters Name=tag:rjob,Values=smoke` should show the machine
`terminated`.
