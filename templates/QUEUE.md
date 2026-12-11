# Problem queue

The open problems of the research, one row each.

How to use it:
- **Status** is one of `open`, `in progress`, `settled`, `parked`. Take an `open` row by setting it to
  `in progress` and writing yourself as **Owner** (a session, an agent name, or `loop/<run-id>` for the
  overnight driver). Set `settled` only when the result is in the ledger, refereed; `parked` needs a reason in
  the attempts log.
- Every attempt, failed ones included, gets an entry in the attempts log (append-only); put the entry ids in
  **Attempts**. **Results** links the files that hold proofs, computations or Lean.
- `research-loop` takes the first `open` row it has not tried, in table order.

| ID | Problem | Status | Owner | Attempts | Results |
|---|---|---|---|---|---|
| P1 | (state the first open problem precisely: objects, quantifiers, what counts as an answer) | open | — | — | — |
