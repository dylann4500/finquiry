---
name: init
description: Set up the current project for the research harness — writes research.toml, the queue, attempts log and ledger, and asks the user for the hard rules (sealed data, private terms). Use when the user wants to start using the harness in a project, or asks to "init" research.
---

Set up this project for the research harness. The `research-init` command does the file work; your job is to
get the few decisions only the user can make, then run it and adjust `research.toml`.

1. Look first: `research-init --dry-run` (add `--root <dir>` if the research lives in a subfolder) shows what it
   would write and which Lean project and LaTeX papers it found. Also check for an existing `research.toml`.
2. Ask the user, in one message, only what you cannot infer:
   - **Research root**: where the research files live (default: the repository root, or the folder that holds the
     papers and Lean project).
   - **Sealed data**: folders no agent may ever read (held-out test sets, unreleased data). Each becomes
     `[rules].sealed`. Rules that must hold in every session on this machine, whatever the folder, belong in the
     user-level rules file `~/.config/research-harness/rules.toml` instead.
   - **Private terms**: names or words that must never leave the machine (web search, literature search, remote
     Lean search). Each becomes `[rules].private_terms`.
   - Anything else agents must never do (an endpoint they must never call, an env variable they must never set),
     and whether pushing or merging should stay blocked (default: blocked).
3. Run `research-init` with the right `--root`, `--name`, `--lean`, `--paper PREFIX=DIR` flags. It never
   overwrites a file.
4. Edit `research.toml` with the user's answers ([rules] above; `[compute].aws_profile` if they use AWS).
5. Run `research-doctor` and fix or report what is missing (ask before installing anything).
6. Help the user write the first rows of the queue: each problem stated precisely (objects, quantifiers, what
   counts as an answer), status `open`.
7. Suggest committing the new files (do not commit unless asked). New sessions in this project will start with
   the research digest; tell the user that.
