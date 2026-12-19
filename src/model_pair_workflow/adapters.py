"""argv templates per agent and role. `planner` also reviews, so both are read-only where the CLI has a flag for it."""

from __future__ import annotations

import shutil

from .config import RoleConfig

TEMPLATES: dict[tuple[str, str], list[str]] = {
    ("claude", "planner"): ["claude", "-p", "{prompt}", "--permission-mode", "plan"],
    ("claude", "executor"): ["claude", "-p", "{prompt}", "--permission-mode", "acceptEdits"],
    ("codex", "planner"): ["codex", "exec", "--sandbox", "read-only", "{prompt}"],
    ("codex", "executor"): ["codex", "exec", "--full-auto", "{prompt}"],
    ("gemini", "planner"): ["gemini", "-p", "{prompt}"],
    ("gemini", "executor"): ["gemini", "-p", "{prompt}"],
}

READ_ONLY_FLAG = {"claude": True, "codex": True, "gemini": False}


def argv_for(role: RoleConfig, kind: str, prompt: str, prompt_file: str) -> list[str]:
    """kind is `planner` or `executor`. A custom role uses its own argv."""
    template = role.argv if role.agent == "custom" else TEMPLATES.get((role.agent, kind), [])
    return [a.replace("{prompt}", prompt).replace("{prompt_file}", prompt_file) for a in template]


def installed(role: RoleConfig, kind: str) -> bool:
    if role.agent == "relay":
        return True
    argv = argv_for(role, kind, "", "")
    return bool(argv) and shutil.which(argv[0]) is not None


def describe() -> list[str]:
    out = []
    for (agent, kind), argv in TEMPLATES.items():
        found = "installed" if shutil.which(argv[0]) else "not on PATH"
        ro = (
            " (read-only flag)"
            if kind == "planner" and READ_ONLY_FLAG[agent]
            else (" (guarded by git fingerprint only)" if kind == "planner" else "")
        )
        out.append(f"{agent:<7} {kind:<9} {found:<12} {' '.join(argv)}{ro}")
    out.append("relay   planner   always       copy a packet to a web chat and paste the reply")
    return out
