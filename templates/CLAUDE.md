## Research harness

This project uses the research harness (`research.toml`). Each session starts with a digest of the hard rules,
the open problems and recent results; subagents get the rules and paths too.

- Coordinate with the `research:coordinate` skill: take a problem from the queue, brief a `research:researcher`,
  have a fresh `research:referee` check the result, and only then record it in the ledger.
- Never record a claim in the ledger before an independent referee (or Lean) has checked it.
- Every approach, failed ones included, gets an entry in the attempts log.
