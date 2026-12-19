"""For a web chat you pay for: build a size-capped packet, put it on the clipboard, read the pasted reply from stdin."""

from __future__ import annotations

import fnmatch
import shutil
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import TextIO

DENY = (
    ".env",
    ".env.*",
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
    "id_rsa*",
    "id_ed25519*",
    "*.keystore",
    "credentials*",
    "secrets*",
    ".npmrc",
    ".pypirc",
    ".netrc",
)


def denied(path: str, extra: Iterable[str] = ()) -> bool:
    name = Path(path).name
    return any(fnmatch.fnmatch(name, p) or fnmatch.fnmatch(path, p) for p in (*DENY, *extra))


def load_pairignore(root: Path) -> list[str]:
    f = root / ".pairignore"
    if not f.exists():
        return []
    return [ln.strip() for ln in f.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.startswith("#")]


def build_packet(request: str, plan: str, diff: str, files: list[Path], root: Path, budget: int) -> str:
    """The request, plan and diff first; then excerpts of changed files while the character budget lasts. Denied files are named, never read."""
    ignore = load_pairignore(root)
    parts = [
        f"# Original request\n\n{request.strip()}\n",
        f"# Plan\n\n{plan.strip() or '(none yet)'}\n",
        f"# Diff\n\n```diff\n{diff}\n```\n",
    ]
    used = sum(len(p) for p in parts)
    skipped: list[str] = []
    for f in files:
        rel = str(f.relative_to(root)) if f.is_absolute() else str(f)
        if denied(rel, ignore):
            skipped.append(f"{rel} (denied by the secrets list or .pairignore)")
            continue
        try:
            body = (root / rel).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            skipped.append(f"{rel} (unreadable)")
            continue
        block = f"# File: {rel}\n\n```\n{body[:6000]}\n```\n"
        if used + len(block) > budget:
            skipped.append(f"{rel} (over the {budget} character budget)")
            continue
        parts.append(block)
        used += len(block)
    if skipped:
        parts.append("# Not included\n\n" + "\n".join(f"- {s}" for s in skipped) + "\n")
    text = "\n".join(parts)
    return text if len(text) <= budget + 2000 else text[:budget] + "\n[packet truncated]"


def copy_to_clipboard(text: str) -> bool:
    """True when a clipboard tool took it; otherwise the caller writes a file."""
    tools = [
        ["pbcopy"],
        ["clip"],
        ["wl-copy"],
        ["xclip", "-selection", "clipboard"],
        ["xsel", "--clipboard", "--input"],
    ]
    for argv in tools:
        if shutil.which(argv[0]):
            try:
                subprocess.run(argv, input=text.encode("utf-8"), check=True, timeout=10)
                return True
            except (subprocess.SubprocessError, OSError):
                continue
    return False


def read_reply(stream: TextIO | None = None) -> str:
    """Everything pasted until end of input (Ctrl-D, or Ctrl-Z then Enter on Windows)."""
    return (stream or sys.stdin).read()
