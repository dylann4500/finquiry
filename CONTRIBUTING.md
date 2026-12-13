# Contributing

Contributions are welcome. Finquiry exists so that long research runs never record an incorrect result as
correct, and changes to it are held to the same standard: each one comes with the evidence that it works.

## Setting up

```bash
git clone https://github.com/dylann4500/finquiry
cd finquiry
python3 -m unittest discover -s tests     # about 2 minutes; Lean, LaTeX and model tests skip if the tool is missing
claude plugin validate .
claude --plugin-dir .                     # a Claude Code session with the plugin loaded from this checkout
```

The layout and the conventions for tools, hooks and state are in [docs/DEVELOPING.md](docs/DEVELOPING.md).

## What a pull request needs

- **A bug fix** comes with a test that fails before the fix and passes after it.
- **A new feature or a change in behaviour** comes with evidence that it helps on real research tasks, not only
  that it runs. The preferred form is an eval case under `evals/` run with `claude plugin eval` and its
  with/without ablation (see `claude plugin eval --help`), with the score difference and the number of runs in the
  pull request. Where an eval does not fit (a new checker, for example), show the failures it catches on real
  inputs and that it raises no false alarms on the existing tests.
- **A change to the guard** (`hooks/guard.py`) comes with test cases for what it must block and for what it must
  still allow, in `tests/test_guard.py`. The guard fails closed: when it cannot read the configuration, it blocks.
- **Nothing project-specific**: no project names, paths, account ids or research content anywhere in the
  repository, tests included. Tests build their own throwaway projects.
- Hooks and `lib/rh` run on the system Python, which can be 3.9: no newer syntax and no third-party packages
  there. Tools in `bin/` that need more run through `uv run --script` with inline metadata.

## Reporting a problem

Open an issue with what you ran, what happened and what you expected. For a guard bypass (a way for an agent to
reach a sealed folder or run a blocked command), say so in the title; the guard is a guardrail rather than a
sandbox (see the safety model in the README), but bypasses are still bugs.

## Licence

By contributing you agree that your contribution is released under the [MIT licence](LICENSE).
