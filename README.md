# research-harness

A harness for long-horizon research with Claude Code: work that runs over days or weeks, across many sessions and
agents, where a wrong result recorded as right is the worst failure. It was built for mathematics and theoretical
computer science with Lean 4 and LaTeX, and its core works for any research whose claims can be checked.

It ships as a Claude Code plugin plus command-line tools. Claude Code does the work; the harness adds:

- **Research state in plain files under git**: a problem queue, an append-only attempts log (failed approaches
  included, so nobody repeats a dead end), and a ledger in which every claim carries its evidence status
  (Lean / proved and refereed / exact computation / estimate / conjecture).
- **Agents with fixed roles**: a researcher that attacks one problem and writes a status table with full proofs and
  exact commands; an adversarial referee that rewrites the checks from scratch and returns a verdict per claim; a
  Lean prover; a literature scout.
- **Hooks that enforce rules instead of asking nicely**: a guard that blocks sealed data, private terms in web
  searches, pushes and merges before they run; a check that a session's changed Lean and LaTeX files compile, with
  no `sorry` and only the allowed axioms, before it may say it is done.
- **Memory that a fresh session can use**: a digest of the rules, the open problems and the latest results at the
  start of every session, the same rules for every subagent, and local semantic search over everything written so
  far.
- **Unattended runs**: a loop that takes open problems one at a time, each in its own git worktree, with a
  researcher then a referee, and leaves a report to read in the morning. It never pushes or merges.

## How it works

There is no separate harness process. Claude Code loads four kinds of add-on from the plugin and the project:

| Part | What | How Claude Code uses it |
|---|---|---|
| **Rules** | `hooks/`: guard, session digest, subagent context, stop check | run at fixed moments (before every tool call, at session and subagent start, before stopping); a guard exit code 2 blocks the call |
| **Roles** | `agents/`: `research:researcher`, `research:referee`, `research:lean-prover`, `research:lit-scout` | subagent types the coordinating session can launch |
| **Tools** | `bin/`: `lean-check`, `paper-check`, `claimgraph`, `semsearch`, `litsearch`, `research-loop`, `rjob`, ... | on the Bash tool's PATH while the plugin is enabled; `semsearch` is also an MCP tool |
| **Procedures** | `skills/`: `/research:init`, `/research:doctor`, `/research:status`, `/research:coordinate` | slash commands and skills |
| **State** | your project: `research.toml`, `QUEUE.md`, `ATTEMPTS.md`, `LEDGER.md`, problem folders | read and written by agents; committed to git |

Everything project-specific lives in one file, `research.toml`, which every hook and tool finds by walking up
from its working directory.

## Install

Requirements: Claude Code, Python 3.9+, git, and [uv](https://docs.astral.sh/uv/). For the Lean tools, elan/lake;
for papers, tectonic (or latexmk) and poppler; for cloud jobs, the AWS CLI.

```bash
git clone <this repository> ~/research-harness
```

In Claude Code:

```
/plugin marketplace add ~/research-harness
/plugin install research@research-harness
```

Then, in your project:

```
/research:doctor        # checks the machine; offers the install commands for what is missing
/research:init          # writes research.toml and the state files, asks for your hard rules
```

`research-doctor` and `research-init` are also plain commands. The semantic search model is downloaded once
(`uv run --script <plugin>/bin/semsearch setup`, about 450 MB); after that `semsearch` never uses the network.

## A day of research

Start Claude Code in the project. The session begins with the research digest: hard rules, open problems with
their owners, recent ledger rows, unread overnight runs. Then, for example:

> Coordinate problem P3.

The `research:coordinate` skill describes the cycle the session follows:

1. read the queue row and the attempts log for P3 (`semsearch` finds related dead ends);
2. brief a `research:researcher`, which writes `problems/q-P3/RESULTS.md`: a status table (proved / Lean /
   verified with scope / conjecture / failed), full proofs, exact commands, failed approaches;
3. brief a fresh `research:referee` with only the result's path, so its check is not anchored on the
   researcher's reasoning; it writes its own code and returns CONFIRMED / CONFIRMED WITH CORRECTION / REFUTED /
   UNCHECKED per item;
4. record confirmed claims in `LEDGER.md`, append the attempts, update the queue.

Nothing enters the ledger on a researcher's word alone.

Overnight, `research-loop` runs the same cycle headless over the open rows (see `docs/tools.md`), and the next
morning's digest lists the runs waiting to be read.

## Configuration

`research.toml` (written by `research-init`; every key is optional):

```toml
[project]
name = "my research"
root = "research"              # the research root R, relative to this file

[rules]
sealed = ["data/holdout"]      # no agent may read, list, search or edit these folders
private_terms = ["ProjectX"]   # never sent to web search, literature search or remote Lean search
forbidden_env = []             # env variables no command may mention or set
forbidden_urls = []            # URL fragments no request may contain
notes = ["Ask before renting GPUs."]

[lean]
project = "lean"               # lake project, relative to R

[papers.A]
dir = "paper"                  # results are referred to as "A 3.2" in the ledger

[compute]
aws_profile = "research"       # enables rjob
```

Rules that must hold in every session on the machine, whatever the folder, go in
`~/.config/research-harness/rules.toml` (a `[rules]` table only; it can add protections, never remove them).
The full reference is in [docs/configuration.md](docs/configuration.md).

## Safety model

The guard is a guardrail for an agent that is trying to follow the rules, not a sandbox against one that is
trying to break them. It parses shell commands (wrappers, `bash -c`, subshells, heredocs) and file paths, and it
fails closed when `research.toml` cannot be read, but a determined process can always find another way to read a
file. For real isolation, combine it with Claude Code's sandbox and permission settings, and keep sealed data
encrypted or off the machine.

## Tools

| Tool | What it does |
|---|---|
| `lean-check FILE` | compiles Lean files and audits every constant's axioms; `--frozen REF` refuses a weakened statement; `--all` audits the library |
| `lean-lsp` | the Lean language server from the shell (goals, diagnostics, tactic trials) for agents without the MCP tools |
| `paper-check DIR` | builds a LaTeX paper and checks undefined references, citations, overfull boxes and the rendered text |
| `claimgraph deps\|impact\|check` | the dependency graph across papers, Lean and the ledger; reports references whose numbers drifted |
| `semsearch "query"` | local semantic + keyword search over all research text (also the MCP tool `semsearch`) |
| `litsearch search\|get\|list` | arXiv / OpenAlex / Semantic Scholar search and a local library of read papers |
| `research-loop` | unattended researcher + referee runs over the queue, one worktree per run |
| `rjob` | batch jobs on EC2 that shut themselves down, with a spend ledger |
| `research-init`, `research-doctor`, `research-status` | set up a project, check the machine, print the state |

Details: [docs/tools.md](docs/tools.md).

## Development

```bash
python3 -m unittest discover -s tests          # about 2 minutes; Lean, LaTeX and model tests skip if missing
claude plugin validate .
claude --plugin-dir .                          # a session with the plugin loaded from this checkout
```

Conventions are in [docs/DEVELOPING.md](docs/DEVELOPING.md).
