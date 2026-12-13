# Changelog

## 1.0.0 (2026-12-13)

First public release, as Finquiry (developed under the working name research-harness).

- Plugin `research`: hooks (guard, session digest, subagent context, stop check), agents (`researcher`,
  `referee`, `lean-prover`, `lit-scout`), skills (`/research:init`, `/research:doctor`, `/research:status`,
  `/research:coordinate`).
- Tools: `lean-check`, `lean-lsp`, `paper-check`, `claimgraph`, `semsearch` (also an MCP server), `litsearch`,
  `research-loop`, `rjob`, `ec2run`, `wsrep`, `mcp-shim`, `research-init`, `research-doctor`, `research-status`.
- Configuration in one `research.toml` per project, plus machine-wide rules in
  `~/.config/research-harness/rules.toml`.
- Example project (`examples/sum-free`), MIT licence, contributing guide, CI on Linux and macOS with Python 3.9
  and 3.13, plus a Linux job with Lean, tectonic and poppler so the Lean, LaTeX and Lean-server tests run too.
- Tested on macOS and on Linux (Amazon Linux 2023) with Lean 4.36, tectonic 0.15 and the search model on the CPU.

Fixed while preparing the release:

- `rjob status` no longer re-checks S3 and EC2 for jobs that are settled (done, lost or cancelled, with the
  machine gone); with 171 old jobs it took over three minutes.
- `semsearch` uses a CUDA GPU when there is one (it used the Apple GPU or the CPU only).
- Tests: the `rjob` runner test found only Homebrew's bash and so was skipped on Linux; the presigned-URL test
  failed on any machine without an AWS profile named `research`; a test HTTP server was left open; the real
  `lean-lsp` test now writes a `lean-toolchain`, which the Lean language server requires of a project.
- The example project ignores `.research/cache/`; README and the `research.toml` template carry the real
  repository URL.
- Renamed to Finquiry: the repository, the marketplace (`/plugin install research@finquiry`) and the docs. The
  plugin, its skills and agents keep the `research:` prefix.
