# Example: sum-free sets

A tiny project for trying the harness. Copy this folder somewhere, `git init` it, open Claude Code there with the
plugin installed, and ask it to coordinate problem P1. You should see:

1. the session digest (rules, the two open problems) at the start of the session;
2. a `research:researcher` subagent writing `problems/q-P1/RESULTS.md` (the answer is ⌈n/2⌉, attained by the
   odd numbers or by the top half) and an entry in `ATTEMPTS.md`;
3. a fresh `research:referee` writing `REFEREE.md` with its own brute-force check;
4. the coordinator recording the confirmed claim in `LEDGER.md` and settling P1 in `QUEUE.md`.

P2 asks for exact counts and a comparison with a known asymptotic: a test of the "verified within scope, not
proved" discipline.
For an unattended run: `research-loop --once --problem P2`.
