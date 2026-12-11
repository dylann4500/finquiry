---
name: status
description: Show the research state — hard rules, open problems with owners, recent ledger rows, overnight runs waiting to be read. Use when the user asks where the research stands or what to work on next.
---

Run `research-status` (add `--all` to include settled and parked problems) and summarise it for the user: which
problems are open, which are in progress and by whom, what entered the ledger recently, and whether overnight runs
are waiting to be read (`~/.research-loop/INBOX.md`). Then suggest the next one or two concrete steps, for
example the open problem with the most promising lead in the attempts log.
