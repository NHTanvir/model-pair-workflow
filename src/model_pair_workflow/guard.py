"""A fingerprint of the working tree. A planner or reviewer that changes it breaks its read-only promise."""

from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path


def git(cwd: Path, *args: str) -> str | None:
    try:
        r = subprocess.run(
            ["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False
        )
    except FileNotFoundError:
        return None
    return r.stdout if r.returncode == 0 else None


def is_repo(cwd: Path) -> bool:
    return git(cwd, "rev-parse", "--is-inside-work-tree") is not None


def fingerprint(cwd: Path) -> str:
    """HEAD, the content of every tracked change, and the path and content hash of every untracked file (outside .pair/)."""
    h = hashlib.sha256()
    h.update((git(cwd, "rev-parse", "HEAD") or "").encode())
    h.update((git(cwd, "diff", "HEAD", "--", ".", ":(exclude).pair") or "").encode())
    for name in sorted(
        (git(cwd, "ls-files", "--others", "--exclude-standard", "-z", "--", ".", ":(exclude).pair") or "").split("\0")
    ):
        if not name:
            continue
        h.update(name.encode())
        try:
            h.update(hashlib.sha256((cwd / name).read_bytes()).digest())
        except OSError:
            h.update(b"?")
    return h.hexdigest()


def dirty(cwd: Path) -> list[str]:
    out = git(cwd, "status", "--porcelain") or ""
    ignore = {"pair.toml", ".pair/"}
    return [
        ln
        for ln in out.splitlines()
        if not (ln.startswith("??") and (ln[3:].strip() in ignore or ln[3:].startswith(".pair")))
    ]


def head(cwd: Path) -> str:
    return (git(cwd, "rev-parse", "HEAD") or "").strip()
