# Attempts log

Append-only: one entry per approach to a problem in the queue, successful or not, newest at the bottom. Never
edit or delete an earlier entry; if an entry turns out wrong, append a correction that names it. The researcher
and lean-prover agents append here when they finish; research-loop copies the entries a run adds into this file
and names the run's branch.

Entry format (copy the block; ids are `T` + a running number):

```
### T<n> · <problem id> · <YYYY-MM-DD> · <who: session, agent or loop/<run-id>>
- Approach: <one or two sentences>
- Outcome: proved | refuted | partial | failed | inconclusive
- Artifacts: <paths, Lean names, commands>
- Why it failed / what is left: <required unless the outcome is proved or refuted>
```

---
