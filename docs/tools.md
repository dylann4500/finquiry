# Tools

Every tool is a command in `bin/`, on the Bash tool's PATH while the plugin is enabled (outside Claude Code, add
`<plugin>/bin` to your PATH). Each finds `research.toml` by walking up from its working directory, prints its full
usage with `--help`, and uses the same exit codes: 0 success, 1 the check failed or nothing was found, 2 usage or
configuration error (some tools add codes for credentials and timeouts; their `--help` lists them).

## Checking work

### lean-check

```bash
lean-check Foo/Bar.lean                 # compile + axiom audit of one file
lean-check --all                        # lake build, then audit every module of the library
lean-check --frozen REF.lean Foo.lean   # the theorems stated in REF (with sorry) must exist in Foo, same type
```

A file fails if it does not compile, uses `sorry`, contains a forbidden word (`[lean].forbidden`, comments and
strings ignored), or if any constant it defines depends on an axiom outside `[lean].axioms`. The axiom audit
catches what a text scan misses: a custom `axiom`, `native_decide`'s auxiliary axiom, a `sorry` hidden in a
dependency. `--frozen` is for statements the coordinator writes and a prover must not weaken.

### paper-check

```bash
paper-check paper/                      # build out of tree with tectonic, report problems
paper-check paper/ --pages 3-5          # also render pages 3-5 to PNG for a visual check
paper-check paper/ --strict --install   # fail on overfull boxes too; copy the PDF into paper/
```

Reports overfull boxes, undefined references and citations, duplicate labels, cited keys missing from the
bibliography and bibliography entries never cited, and writes the PDF's text so a check can read what the reader
reads.

### claimgraph

```bash
claimgraph deps "A 3.2"                 # everything Theorem 3.2 of paper A rests on
claimgraph impact lem:key               # everything that rests on a lemma: results, Lean, ledger rows
claimgraph check                        # numbers in the ledger / Lean docstrings that no longer match
claimgraph check --accept               # pin the current reading after an intended renumbering
```

Builds one graph from the papers' `\label`/`\ref` structure, the Lean project's constants and imports, and the
references in the ledger, the Lean README and Lean docstrings. Use `impact` before changing a statement and
`check` after editing a paper.

## Finding things

### semsearch

```bash
semsearch "the parity argument for odd cycles"        # top chunks with path:line and score
semsearch "lower bound" --paths 'problems/**' -k 5
semsearch index --full                                # rebuild the index
```

Local semantic + keyword search over the research text (`[search]` globs): papers, results, referee reports,
attempts, notes. Once the model is downloaded (`uv run --script bin/semsearch setup`), nothing leaves the machine:
the process refuses network connections. Also an MCP tool, `semsearch`, in sessions with the plugin.

### litsearch

```bash
litsearch search "chromatic number sparse random graphs" --source all
litsearch get 2101.01234                # open-access PDF + text + notes file into the library
litsearch list
```

Queries go to arXiv, OpenAlex and Semantic Scholar, so they must be generic; a query containing one of
`[rules].private_terms` is refused before anything is sent.

### lean-lsp

```bash
lean-lsp goal Foo/Bar.lean 42           # proof state at line 42
lean-lsp try Foo/Bar.lean 42 'simp' 'omega' 'linarith'
lean-lsp search "Finset.card_le"        # offline name search
```

The Lean language server from the shell, for agents without the `mcp__lean-lsp__*` tools. It runs
[lean-lsp-mcp](https://github.com/oOo0oOo/lean-lsp-mcp) behind `mcp-shim` (one warm server per project), with the
tools that would send proof goals to remote services disabled. `research-init` also registers lean-lsp-mcp as a
project MCP server, so the main session gets the native tools.

## Running work

### research-loop

```bash
research-loop --dry-run                 # which problem would run next, and the prompts
research-loop --once                    # one run on the first open problem
research-loop --problem P4 --max-runs 3
touch ~/.research-loop/STOP             # stop after the current run
```

For each open queue row: a new git worktree and branch `loop/<ID>-<stamp>`, a headless researcher
(`claude -p`, turn- and time-limited), then a headless referee on its result, each committed by the driver. Each
run writes `~/.research-loop/runs/<run>/SUMMARY.md` and a line in `~/.research-loop/INBOX.md`, which the next
session's digest shows. It never pushes or merges; the coordinator reads the referee report and takes the files
it wants with `git checkout loop/<run> -- <paths>`.

It stops when the queue has no untried open row, after `[loop].max_failures` failed runs in a row, on an auth or
usage-limit error, or when the STOP file exists. There is no spending cap beyond these: bound it with
`--max-runs`. Run it in a terminal or as one background command.

### rjob and ec2run

Batch jobs on EC2 that shut themselves down. See [compute.md](compute.md).

## Setup and state

| Command | What it does |
|---|---|
| `research-init` | writes `research.toml`, the state files, `.gitignore` and `CLAUDE.md` entries, and the lean-lsp MCP entry; never overwrites; `--dry-run` shows the plan |
| `research-doctor` | checks Python, git, Claude Code, uv, the search model, and (as configured) Lean, LaTeX and AWS; prints the fix for each missing item; installs nothing |
| `research-status` | the session digest in full; `--all` adds settled and parked problems |

## Helpers

| Command | What it does |
|---|---|
| `mcp-shim` | calls any stdio MCP server's tools from the shell through a warm background process |
| `wsrep` | find-and-replace that tolerates re-wrapped whitespace (for LaTeX edits); writes only if the match count is exact |
