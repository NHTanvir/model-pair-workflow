"""Run one role: spawn without a shell, save the output in the round folder, kill the process tree on timeout."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass
class RoleResult:
    exit_code: int | None
    timed_out: bool
    output: str


def kill_tree(proc: subprocess.Popen[bytes]) -> None:
    if proc.poll() is not None:
        return
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True, check=False)
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()


def run_role(argv: list[str], cwd: Path, out: Path, timeout_s: float, echo: bool = False) -> RoleResult:
    out.parent.mkdir(parents=True, exist_ok=True)
    kwargs: dict[str, Any] = (
        {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)}
        if sys.platform == "win32"
        else {"start_new_session": True}
    )
    chunks: list[bytes] = []
    with out.open("wb") as fh:
        try:
            proc = subprocess.Popen(
                argv, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, **kwargs
            )
        except OSError as error:
            msg = f"cannot start {argv[0]}: {error}\n".encode()
            fh.write(msg)
            return RoleResult(127, False, msg.decode())

        def pump() -> None:
            assert proc.stdout is not None
            for line in iter(proc.stdout.readline, b""):
                chunks.append(line)
                fh.write(line)
                fh.flush()
                if echo:
                    sys.stdout.write(line.decode("utf-8", "replace"))

        t = threading.Thread(target=pump, daemon=True)
        t.start()
        try:
            proc.wait(timeout=timeout_s)
            timed_out = False
        except subprocess.TimeoutExpired:
            kill_tree(proc)
            timed_out = True
        t.join(timeout=5)
    return RoleResult(None if timed_out else proc.returncode, timed_out, b"".join(chunks).decode("utf-8", "replace"))
