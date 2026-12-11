# research.toml reference

Every hook and tool finds `research.toml` by walking up from its working directory (`RESEARCH_CONFIG` overrides).
Unknown sections or keys, and values of the wrong type, are errors: the guard then blocks every tool call except
editing the config file, so a typo cannot silently switch a rule off.

Paths are relative to the research root `R` (`[project].root`, itself relative to the folder holding
`research.toml`).

## [project]

| Key | Default | Meaning |
|---|---|---|
| `name` | `""` | shown in digests |
| `root` | `"."` | the research root R |
| `branches` | `[]` | the session digest speaks only on these branches (globs, e.g. `["research", "loop/*"]`); empty = every branch |

## [state]

| Key | Default | Meaning |
|---|---|---|
| `queue` | `QUEUE.md` | open problems: a markdown table `ID \| Problem \| Status \| Owner \| Attempts \| Results`; IDs like `P1`, `A12` |
| `attempts` | `ATTEMPTS.md` | append-only log, one entry per approach |
| `ledger` | `LEDGER.md` | claims with their evidence status |
| `reproduce` | `REPRODUCE.md` | how to rerun every figure |
| `problems` | `problems` | one folder per problem (`q-<ID>/RESULTS.md`, `REFEREE.md`, scripts) |

## [rules]

Enforced by the guard hook before each tool call, and stated to every session (digest) and subagent (context).

| Key | Default | Meaning |
|---|---|---|
| `sealed` | `[]` | folders no agent may read, list, search, edit or name in a shell command. Matched by their last two path segments anywhere (so every clone and worktree is covered) and by absolute location. Give at least two segments (`data/holdout`, not `holdout`). A recursive Grep whose root contains a sealed folder is blocked unless it excludes it with a `!` glob. |
| `forbidden_env` | `[]` | environment variables no shell command may mention and no file edit may assign |
| `forbidden_urls` | `[]` | URL fragments: blocked in shell network calls (curl, wget, requests, ...), WebFetch and browser tools |
| `private_terms` | `[]` | words (case-insensitive, whole words) never sent out: WebSearch, WebFetch URLs, remote search MCP tools (Loogle, LeanSearch, web search servers), `litsearch`, `lean-lsp loogle`, and shell commands that contact a non-local host |
| `no_push` | `true` | block `git push` |
| `no_merge` | `true` | block `git merge`, `git pull` and `gh pr merge` |
| `safe_stash` | `true` | block bare `git stash`, `git stash pop` and other forms that act on the shared stash stack's top entry |
| `notes` | `[]` | further rules in words; shown in every digest and subagent context, not enforced |

### The user-level rules file

`~/.config/research-harness/rules.toml` (or `$RESEARCH_RULES`) holds a `[rules]` table that applies in every
session on the machine, inside a project or not. Its lists are added to the project's; its booleans can switch a
protection on but never off. Use it for data that must stay sealed from everywhere, for example:

```toml
[rules]
sealed = ["/Users/me/data/benchmark/holdout"]
private_terms = ["CodenameX"]
```

## [lean]

| Key | Default | Meaning |
|---|---|---|
| `project` | `""` | lake project folder; empty = no Lean |
| `library` | folder name | root module name |
| `forbidden` | `["sorry", "admit", "native_decide"]` | words that fail `lean-check` (comments and strings are ignored) |
| `axioms` | `["propext", "Classical.choice", "Quot.sound"]` | the only axioms a constant may depend on |

## [papers]

One table per LaTeX paper (a folder holding `main.tex`). The prefix is how the ledger and Lean docstrings refer
to the paper's results (`A 3.2`, `A Lemma 4.1`, `A (7.1)`); the first paper is the default.

```toml
[papers.A]
dir = "paper/main"
words = ["[Pp]reprint"]        # regexes that also name this paper ("the preprint's Theorem 3")
cites = {}

[papers.B]
dir = "paper/sequel"
words = ["[Ss]equel"]
cites = {N1 = "A"}             # B's \bibitem{N1} is paper A: "Theorem 5.4 of [N1]" links to A 5.4
```

## [search]

| Key | Default | Meaning |
|---|---|---|
| `include` | `["**/*.md", "**/*.tex"]` | globs (relative to R) that semsearch indexes (.md, .tex, .txt, .lean, .py files) |
| `exclude` | `[]` | globs to leave out |

## [literature]

| Key | Default | Meaning |
|---|---|---|
| `library` | `library` | where `litsearch get` keeps PDFs, text and notes |

## [compute]

| Key | Default | Meaning |
|---|---|---|
| `aws_profile` | `""` | AWS profile for `rjob` and the loop; empty = no AWS |
| `region` | `us-east-1` | |
| `bucket` | `""` | S3 bucket for job outputs; default `research-jobs-<account id>` |

A least-privilege IAM policy for the agents' user is in `docs/aws-research-agent-policy.json` (replace
`ACCOUNT_ID`).

## [loop]

| Key | Default | Meaning |
|---|---|---|
| `base` | `""` | branch the run worktrees start from; empty = the current branch |
| `researcher_turns` | `250` | |
| `referee_turns` | `150` | |
| `run_hours` | `6.0` | wall-clock limit per agent |
| `max_failures` | `3` | stop after this many failed runs in a row |
