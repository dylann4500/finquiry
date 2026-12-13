<p align="center">
  <img src="docs/assets/banner.svg" alt="Finquiry: a research harness for Claude Code" width="100%">
</p>

<p align="center">
  <a href="https://github.com/dylann4500/finquiry/actions/workflows/test.yml"><img src="https://github.com/dylann4500/finquiry/actions/workflows/test.yml/badge.svg" alt="tests"></a>
  <a href="CHANGELOG.md"><img src="https://img.shields.io/badge/version-1.0.0-01153e" alt="version 1.0.0"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/licence-MIT-2ea44f" alt="MIT licence"></a>
  <a href="https://code.claude.com/docs/en/plugins"><img src="https://img.shields.io/badge/Claude%20Code-plugin-d97757" alt="Claude Code plugin"></a>
  <img src="https://img.shields.io/badge/python-3.9%2B-3776ab?logo=python&logoColor=white" alt="Python 3.9+">
  <img src="https://img.shields.io/badge/Lean-4-bdf2fb" alt="Lean 4">
  <img src="https://img.shields.io/badge/platform-macOS%20%7C%20Linux-8b9bb4" alt="macOS and Linux">
</p>

<p align="center">
  <a href="#installation">Installation</a> ·
  <a href="#architecture">Architecture</a> ·
  <a href="#the-research-cycle">The research cycle</a> ·
  <a href="#tools">Tools</a> ·
  <a href="docs/configuration.md">Configuration</a> ·
  <a href="CONTRIBUTING.md">Contributing</a>
</p>

---

**Finquiry is a research harness for Claude Code.** It supports long-horizon research: work that spans days or
weeks and many sessions and agents, in settings where recording an incorrect result as correct is the most costly
failure. It was developed for mathematics and theoretical computer science, with Lean 4 and LaTeX, and its core
applies to any research whose claims can be checked independently.

Finquiry is distributed as a Claude Code plugin together with a set of command-line tools. Claude Code carries out
the research; Finquiry provides the structure around it.

| Component | Description |
|---|---|
| **Research state under version control** | A problem queue; an append-only log of attempts, failed approaches included, so that dead ends are recorded rather than repeated; and a ledger in which every claim carries an evidence status: formalised in Lean, proved and refereed, exact computation, numerical estimate or conjecture. |
| **Agents with separated roles** | A researcher that works on one problem and reports a status table with complete proofs and exact commands; an independent referee that re-derives each check from scratch and returns a verdict for each claim; a Lean prover; a literature scout. |
| **Enforced constraints** | A guard hook evaluates every tool call before it runs and blocks access to sealed data, private terms in web queries, and pushes or merges. A stop check prevents a session from finishing while any Lean or LaTeX file it changed fails to compile, contains `sorry` or depends on axioms outside the allowed set. |
| **Persistent context** | Each session begins with a digest of the rules, the open problems and the most recent results; each subagent receives the same rules; a local semantic index covers all research text written so far. |
| **Unattended operation** | A loop processes open problems one at a time, each in its own git worktree, with a researcher followed by a referee, and writes a report for later review. It never pushes or merges. |

<p align="center">
  <img src="docs/assets/digest.svg" alt="The research digest Finquiry prints at the start of every Claude Code session" width="92%">
  <br>
  <sub><b>Figure 1.</b> The digest printed at the start of a session in the bundled example project.</sub>
</p>

## Installation

> [!NOTE]
> Requirements: [Claude Code](https://code.claude.com), Python 3.9 or later, git and [uv](https://docs.astral.sh/uv/).
> Optional: elan and lake for Lean, tectonic and poppler for papers, and the AWS CLI for cloud jobs.
> `/research:doctor` checks each of these and prints install commands for any that are missing.

**1. Clone the repository**

```bash
git clone https://github.com/dylann4500/finquiry ~/finquiry
```

**2. Install the plugin in Claude Code**

```
/plugin marketplace add ~/finquiry
/plugin install research@finquiry
```

**3. Initialise a project**

```
/research:doctor        # checks dependencies and prints install commands for any that are missing
/research:init          # writes research.toml and the state files, and records the project's hard rules
```

Both are also available as shell commands, `research-doctor` and `research-init`. The embedding model used by
semantic search is downloaded once (`uv run --script ~/finquiry/bin/semsearch setup`, about 450 MB); `semsearch`
runs offline thereafter.

### Example project

The repository includes a small example project, [`examples/sum-free`](examples/sum-free), with two problems on
sum-free sets whose answers are known, so the agents' reports can be checked against the literature. Copy the
folder, initialise it as a git repository, open Claude Code inside it and ask it to coordinate problem P1.

## Architecture

Finquiry runs inside Claude Code; there is no separate service. The plugin supplies four kinds of component, and
all research state is kept as plain files in the project's repository.

```mermaid
flowchart LR
    P["<b>Finquiry plugin</b><br/>hooks · agents<br/>skills · tools"] -->|loaded into| S(["<b>Claude Code</b><br/>session and subagents"])
    S <-->|"read, write,<br/>commit"| R[("<b>project repository</b><br/>research.toml · QUEUE.md<br/>ATTEMPTS.md · LEDGER.md")]
    G{{"guard hook"}} -.->|"evaluates each tool call<br/>before it runs"| S
    C{{"stop check"}} -.->|"Lean and LaTeX must pass<br/>before an agent finishes"| S
```

| Component | Location | Role |
|---|---|---|
| **Hooks** | `hooks/`: guard, session digest, subagent context, stop check | Run at fixed points: before every tool call, at the start of a session or subagent, and before stopping. A guard exit code of 2 blocks the call. |
| **Agents** | `agents/`: `research:researcher`, `research:referee`, `research:lean-prover`, `research:lit-scout` | Subagent types that the coordinating session can launch. |
| **Tools** | `bin/`: `lean-check`, `paper-check`, `claimgraph`, `semsearch`, `litsearch`, `research-loop`, `rjob`, and others | On the Bash tool's `PATH` while the plugin is enabled; `semsearch` is also exposed as an MCP tool. |
| **Skills** | `skills/`: `/research:init`, `/research:doctor`, `/research:status`, `/research:coordinate` | Slash commands and written procedures. |
| **State** | The project: `research.toml`, `QUEUE.md`, `ATTEMPTS.md`, `LEDGER.md`, problem folders | Read and written by agents, and committed to git. |

All project-specific configuration lives in a single file, `research.toml`, which each hook and tool locates by
searching upward from its working directory.

## The research cycle

A coordinating session works through one problem at a time, following the procedure in the
`research:coordinate` skill; it is invoked, for example, by asking Claude Code to coordinate problem P3.

```mermaid
flowchart LR
    Q[("<b>QUEUE.md</b><br/>open problem")] --> R["<b>researcher</b><br/>works on it"]
    R -->|"RESULTS.md:<br/>proofs, commands"| F["<b>referee</b><br/>fresh context,<br/>re-derives each check"]
    F -->|CONFIRMED| L[("<b>LEDGER.md</b><br/>claim and evidence")]
    F -->|"REFUTED or<br/>UNCHECKED"| AT[("<b>ATTEMPTS.md</b><br/>approach and outcome")]
    R -.->|every approach| AT
    L -.->|"settled or<br/>refined"| Q
```

1. Review the queue entry and the attempts log for P3; `semsearch` retrieves related earlier attempts.
2. A `research:researcher` subagent works on the problem and writes `problems/q-P3/RESULTS.md`: a status table
   (proved, formalised in Lean, verified within a stated scope, conjectured or failed), complete proofs, the exact
   commands behind every computation, and the approaches that failed.
3. A `research:referee` subagent, started with a fresh context and given only the path to the results, re-derives
   each check independently, so that its assessment is not anchored on the researcher's reasoning. It returns
   CONFIRMED, CONFIRMED WITH CORRECTION, REFUTED or UNCHECKED for each claim.
4. Confirmed claims are recorded in `LEDGER.md` with their evidence, every attempt is appended to `ATTEMPTS.md`,
   and the queue is updated.

> [!IMPORTANT]
> A claim enters the ledger only after an independent referee has confirmed it.

For unattended operation, `research-loop` runs the same cycle without a coordinating session over the open queue
entries, one git worktree per run (see [docs/tools.md](docs/tools.md)). The session digest lists completed runs
awaiting review.

## Configuration

`research.toml` is created by `research-init`, and every key is optional. A minimal configuration:

```toml
[project]
name = "my research"
root = "research"              # the research root R, relative to this file

[rules]
sealed = ["data/holdout"]      # no agent may read, list, search or edit these folders
private_terms = ["ProjectX"]   # never sent to web search, literature search or remote Lean search
```

<details>
<summary><b>Full example</b></summary>

```toml
[project]
name = "my research"
root = "research"              # the research root R, relative to this file

[rules]
sealed = ["data/holdout"]      # no agent may read, list, search or edit these folders
private_terms = ["ProjectX"]   # never sent to web search, literature search or remote Lean search
forbidden_env = []             # environment variables no command may mention or set
forbidden_urls = []            # URL fragments no request may contain
notes = ["Request approval before using paid GPU instances."]

[lean]
project = "lean"               # lake project, relative to R

[papers.A]
dir = "paper"                  # results are cited as "A 3.2" in the ledger

[compute]
aws_profile = "research"       # enables rjob
```

</details>

Constraints that must apply to every session on the machine, regardless of project, belong in
`~/.config/research-harness/rules.toml`. It holds a `[rules]` table only and can add constraints but never relax
them. See [docs/configuration.md](docs/configuration.md) for the full reference and
[docs/compute.md](docs/compute.md) for cloud jobs.

## Safety model

When an agent attempts an action that a rule forbids, the guard blocks the call before it executes and returns
the reason to the agent:

```text
BLOCKED by the research guard (Bash): `git push` is blocked (hard rule: never push). Commit locally; the owner pushes.
```

> [!WARNING]
> The guard is a safeguard for an agent that intends to follow the rules; it is not a sandbox against one that
> intends to circumvent them. It parses shell commands (including wrappers, `bash -c`, subshells and heredocs) and
> file paths, and it fails closed when `research.toml` cannot be read, but a determined process can always find
> another route to a file. Where isolation matters, combine it with Claude Code's sandbox and permission settings,
> and keep sealed data encrypted or off the machine.

## Tools

| Tool | Description |
|---|---|
| `lean-check FILE` | Compiles Lean files and audits the axioms of every constant; `--frozen REF` rejects a weakened statement; `--all` audits the whole library. |
| `lean-lsp` | The Lean language server (goals, diagnostics, tactic trials) on the command line, for agents without MCP access. |
| `paper-check DIR` | Builds a LaTeX paper and reports undefined references and citations, overfull boxes and problems in the rendered text. |
| `claimgraph deps\|impact\|check` | Builds the dependency graph across papers, Lean and the ledger, and reports references whose numbering has drifted. |
| `semsearch "query"` | Local hybrid search (embeddings and keywords) over all research text; also available as an MCP tool. |
| `litsearch search\|get\|list` | Searches arXiv, OpenAlex and Semantic Scholar, and maintains a local library of papers read. |
| `research-loop` | Runs researcher and referee sessions unattended over the queue, one worktree per run. |
| `rjob` | Runs batch jobs on EC2 instances that terminate themselves, and records spending in a ledger. |
| `research-init`, `research-doctor`, `research-status` | Initialise a project, check dependencies and print the current research state. |

See [docs/tools.md](docs/tools.md) for details.

## Roadmap

New features are accepted with an evaluation showing that they improve results on research tasks (see
[CONTRIBUTING.md](CONTRIBUTING.md)). Planned work:

- [ ] **Evaluation suite.** Cases under `evals/` for `claude plugin eval`, built from the example project, so that
  changes to agents, hooks and skills can be measured against a baseline without the plugin.
- [ ] **Structured memory for long problems.** A concise per-problem state (established results, dead ends with
  reasons, open leads) rewritten after each referee verdict; an append-only journal per loop, read by the session
  digest; and a check that flags researcher runs that recorded no attempt. Existing memory tools will be evaluated
  against these designs before anything is built.
- [ ] **Plugin directory.** Submission to the Claude Code plugin directory.

## Contributing

Bug reports, fixes and new checks are welcome. Fixes should include a regression test, and new features evidence
that they improve results on research tasks; see [CONTRIBUTING.md](CONTRIBUTING.md).

```bash
python3 -m unittest discover -s tests          # about 2 minutes; Lean, LaTeX and model tests are skipped if the tools are absent
claude plugin validate .
claude --plugin-dir .                          # a session with the plugin loaded from this checkout
```

The repository layout and conventions are described in [docs/DEVELOPING.md](docs/DEVELOPING.md).

## Licence

Released under the [MIT licence](LICENSE).
