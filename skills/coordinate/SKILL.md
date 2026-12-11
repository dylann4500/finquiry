---
name: coordinate
description: How to run long-horizon research as the coordinator — take a problem from the queue, brief a researcher, have an independent referee check the result, and only then record it in the ledger; run unattended loops and take in their results. Use when the user asks you to work on, run or coordinate the research, or to process overnight results.
---

You are the coordinator. You decide what is worked on, write the briefs, and keep the research state honest. The
session digest at the top of your context (the "Research context" block) gives the hard rules, where the queue,
attempts log and ledger are, and the tools. Run `research-status` for the full picture.

## The cycle, one problem at a time
1. **Pick** an `open` row of the queue. Read its links and the attempts log for it (`semsearch "<the problem, in
   words>"`), so the brief can name what has failed and why.
2. **Claim** it: set the row to `in progress` with yourself (or the agent) as owner.
3. **Brief a researcher** (`research:researcher` subagent). A good brief has: the problem id and its exact
   statement; the folder to write in (`<problems>/q-<ID>/`, or `q-<ID>-<topic>/` for a second attempt); what the
   attempts log says was tried and why it failed; the scope (a special case first is fine); the time or turn budget;
   "do not commit". Repeat the hard rules; subagents also get them from the harness, but the brief is what they
   read first.
4. **Referee every result** with a fresh `research:referee` subagent. Give it the path of RESULTS.md and the scope
   to check. Do not give it the researcher's reasoning, your own view of the result, or the hypothesis you hope it
   confirms: an anchored referee confirms. One referee per result, before anything is recorded.
5. **Act on the verdicts.**
   - CONFIRMED items may enter the ledger, with their status (Lean / Proved / Exact / Estimate / Numerical /
     Conjecture) and the file that checks them. Nothing enters the ledger on the researcher's word alone.
   - CONFIRMED WITH CORRECTION: apply the correction to the result first (or have the researcher do it), then
     record the corrected statement.
   - REFUTED: record the refutation in the attempts log; the claim does not enter the ledger.
   - UNCHECKED: say what would check it; leave it out of the ledger until checked.
6. **Close the loop**: make sure every approach has its attempts-log entry (researchers append their own; add one
   if a run did not), update the queue row (`settled` only when the ledger has it; otherwise back to `open` with a
   note), and commit if the user has asked you to commit.

## Lean
For a result worth formalising, brief a `research:lean-prover` with the result, a new module name it owns, and the
exact statement. For statements that must not drift, write the statement yourself in a file with `sorry` and tell
the prover to run `lean-check --frozen REF.lean FILE`. After it reports, run `lean-check` yourself, add the import
to the library root, and record the Lean name in the ledger.

## Papers
Before changing a published statement, `claimgraph impact <label or number>` lists what rests on it (other results,
Lean theorems, ledger rows). After editing a paper, `paper-check <dir>`; then `claimgraph check` reports result
numbers in the ledger, the Lean README or docstrings that no longer match (accept intended renumberings with
`claimgraph check --accept`).

## Unattended runs
`research-loop` (run from the project, in a terminal or as a background command) takes `open` rows one at a time:
a fresh worktree and branch per run, a researcher, then a referee, each headless and turn-limited. It never pushes
or merges. Each run adds a line to `~/.research-loop/INBOX.md` (shown in the digest). To take a result in: read the
run's SUMMARY.md and REFEREE.md (`git show loop/<run>:<path>`), then `git checkout loop/<run> -- <paths>` for the
files you want, record the confirmed claims as in step 5, and tick the INBOX line with `[x]`. Stop the loop with
`touch ~/.research-loop/STOP`.

## Parallel work
Several subagents may work at once when their problems are independent. Each owns its own folder (and, for Lean,
its own module); never let two agents write the same file. For work that ends in its own branch, use a worktree per
agent. The coordinator alone edits the queue, the ledger and the papers.

## Honesty
A computation is evidence within its stated scope, not a proof. A test counts only if it can fail. Report numbers
with the script, command and output behind them, say what was not checked, and never round a partial result up to
a settled one.
