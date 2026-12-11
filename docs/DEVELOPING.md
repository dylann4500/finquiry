# Developing the harness

## Layout

| Path | What |
|---|---|
| `.claude-plugin/plugin.json`, `marketplace.json` | the Claude Code plugin manifest and a one-plugin marketplace |
| `hooks/` | `hooks.json` and the hook scripts (guard, digest, subagent context, stop check) |
| `agents/` | subagent definitions (`research:researcher`, `research:referee`, ...) |
| `skills/` | slash commands (`/research:init`, `/research:doctor`, ...) and procedural skills |
| `bin/` | command-line tools; Claude Code puts this folder on the Bash tool's PATH while the plugin is enabled |
| `lib/rh/` | shared Python library: `config.py` (research.toml), `context.py` (digest text) |
| `lib/` | helper modules and data used by the tools (`ec2run.py`, `lean-lsp-mcp.json`, `pdfkit_helper.swift`) |
| `templates/` | files `research-init` copies into a new project |
| `examples/` | a small example project |
| `tests/` | unit tests (`python3 -m unittest discover -s tests`) |

## Conventions for tools in `bin/`

- Find the project with `rh.config.load()` (walks up from the working directory to `research.toml`;
  `RESEARCH_CONFIG=/path/to/research.toml` overrides). Every path a tool uses comes from the config:
  `cfg.root` (the research root R), `cfg.path("queue" | "attempts" | "ledger" | "reproduce" | "problems" |
  "library" | "lean")`, `cfg.paper_dirs()`, `cfg.lean_library()`. No tool hardcodes a project path.
- Import the library with
  `sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "lib"))`.
- Harness state that belongs in git (for example claimgraph's pins) lives in `R/.research/`
  (`cfg.state_dir()`); rebuildable caches in `R/.research/cache/<tool>/` (`cfg.cache_dir(name)`), which
  `research-init` adds to `.gitignore`. Per-user caches (models, sockets) go under `~/.cache/research-harness/`.
- Hooks run on whatever `python3` is on PATH, which is 3.9 on macOS: hook code and `lib/rh` use no 3.10+
  syntax and no third-party packages (TOML is parsed by the vendored tomli in `lib/rh/_vendor`).
  Tools may need a newer Python or packages; those run through `uv run --script` with inline metadata.
- Nothing project-specific in this repository: no project names, paths, account ids or research
  content. Tests build their own throwaway projects.
