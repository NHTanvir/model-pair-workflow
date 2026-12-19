"""What the reviewer sees is captured here, by the orchestrator, never reported by the executor."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

from .guard import git

MAX_DIFF = 60000


def capture_diff(cwd: Path, base: str, out: Path) -> str:
    """git diff against the starting commit, plus the content of new untracked files."""
    diff = git(cwd, "diff", base, "--", ".", ":(exclude).pair") or ""
    extra = []
    for name in sorted(
        (git(cwd, "ls-files", "--others", "--exclude-standard", "-z", "--", ".", ":(exclude).pair") or "").split("\0")
    ):
        if not name:
            continue
        try:
            body = (cwd / name).read_text(encoding="utf-8")[:8000]
        except (OSError, UnicodeDecodeError):
            body = "(binary or unreadable file)"
        extra.append(f"diff --git a/{name} b/{name}\nnew file\n" + "\n".join(f"+{ln}" for ln in body.splitlines()))
    text = diff + ("\n" if diff and extra else "") + "\n".join(extra)
    if len(text) > MAX_DIFF:
        text = text[:MAX_DIFF] + f"\n[diff truncated at {MAX_DIFF} characters]"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    return text


@dataclass
class Verify:
    ok: bool
    exit_code: int | None
    tail: str


def run_verify(argv: list[str], cwd: Path, out: Path, timeout_s: float) -> Verify:
    try:
        r = subprocess.run(
            argv,
            cwd=cwd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_s,
            check=False,
        )
        text, code = r.stdout + r.stderr, r.returncode
    except FileNotFoundError:
        text, code = f"verify command not found: {argv[0]}", 127
    except subprocess.TimeoutExpired:
        text, code = f"verify timed out after {timeout_s:.0f}s", None
    tail = "\n".join(text.strip().splitlines()[-60:])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(f"exit code: {code}\n{tail}\n", encoding="utf-8")
    return Verify(code == 0, code, tail)
