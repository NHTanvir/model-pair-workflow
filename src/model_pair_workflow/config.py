"""pair.toml, read as data. Unknown keys and wrong types are errors."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

AGENTS = ("claude", "codex", "gemini", "relay", "custom")


class ConfigError(Exception):
    pass


@dataclass
class RoleConfig:
    agent: str
    argv: list[str] = field(default_factory=list)


@dataclass
class Config:
    verify: list[str]
    planner: RoleConfig
    executor: RoleConfig
    max_rounds: int = 4
    role_timeout_minutes: int = 30
    verify_timeout_minutes: int = 20
    packet_chars: int = 60000


def _role(data: Any, name: str, where: str) -> RoleConfig:
    if not isinstance(data, dict):
        raise ConfigError(f"{where}: [{name}] is required")
    for k in data:
        if k not in ("agent", "argv"):
            raise ConfigError(f"{where}: [{name}] unknown key '{k}' (agent, argv)")
    agent = data.get("agent")
    if agent not in AGENTS:
        raise ConfigError(f"{where}: [{name}].agent must be one of {', '.join(AGENTS)}")
    argv = data.get("argv", [])
    if not isinstance(argv, list) or not all(isinstance(a, str) for a in argv):
        raise ConfigError(f"{where}: [{name}].argv must be a list of strings (never a shell string)")
    if agent == "custom" and not argv:
        raise ConfigError(
            f'{where}: [{name}] agent = "custom" needs an argv list, for example ["my-agent", "{{prompt_file}}"]'
        )
    if name == "executor" and agent == "relay":
        raise ConfigError(
            f"{where}: the executor edits files, so it cannot be a relay; use claude, codex, gemini or custom"
        )
    return RoleConfig(agent, list(argv))


def parse(data: dict[str, Any], where: str = "pair.toml") -> Config:
    known = {
        "verify",
        "max_rounds",
        "role_timeout_minutes",
        "verify_timeout_minutes",
        "packet_chars",
        "planner",
        "executor",
    }
    for k in data:
        if k not in known:
            raise ConfigError(f"{where}: unknown key '{k}' (known: {', '.join(sorted(known))})")
    v = data.get("verify")
    if not isinstance(v, list) or not v or not all(isinstance(x, str) for x in v):
        raise ConfigError(f'{where}: \'verify\' must be an argv list such as ["npm", "test"] (never a shell string)')
    cfg = Config(list(v), _role(data.get("planner"), "planner", where), _role(data.get("executor"), "executor", where))
    for key in ("max_rounds", "role_timeout_minutes", "verify_timeout_minutes", "packet_chars"):
        if key in data:
            val = data[key]
            if isinstance(val, bool) or not isinstance(val, int) or val < 1:
                raise ConfigError(f"{where}: '{key}' must be a positive integer")
            setattr(cfg, key, val)
    return cfg


def load(path: Path) -> Config:
    if not path.exists():
        raise ConfigError(f"{path} not found. Run: model-pair init")
    try:
        return parse(tomllib.loads(path.read_text(encoding="utf-8")), str(path))
    except tomllib.TOMLDecodeError as error:
        raise ConfigError(f"{path} is not valid TOML: {error}") from error
