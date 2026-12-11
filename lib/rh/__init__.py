"""Shared library of the research harness: configuration discovery and loading.

Hooks run on whatever `python3` is first on PATH (macOS ships 3.9), so everything here is
plain Python 3.9 with no third-party imports (TOML is read with a vendored copy of tomli).
"""
from .config import Config, ConfigError, find_config, load, user_rules_path  # noqa: F401
