# Claims ledger

Every claim of the research, with its status and how it is checked. A claim enters this file only after an
independent referee has checked it (or Lean has). Statuses:

- **Lean**: proved in Lean with the allowed axioms only; the formal statement may be narrower than the text's.
- **Proved**: proved in writing and checked by an independent referee; not formalised.
- **Exact**: an exact computation (integers or rationals) by a script that prints the figure.
- **Estimate**: Monte Carlo or a statistical extrapolation, with the stated interval.
- **Numerical**: a numerical solution with the stated accuracy.
- **Conjecture** / **Disproved** / **Open**.

| Claim | Status | Checked by |
|---|---|---|
