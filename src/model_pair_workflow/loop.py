"""plan -> execute -> verify -> review -> next round | done | stop. State lives in .pair/<run>/state.json so `resume` works."""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import evidence, guard, prompts, relay, verdict
from .adapters import argv_for
from .config import Config
from .prompts import Round
from .roles import run_role

PHASES = ("plan", "execute", "verify", "review")
DONE, STOPPED, ABORTED = 0, 1, 1


@dataclass
class State:
    run: str
    request: str
    base: str
    round: int = 1
    phase: str = "plan"
    status: str = "running"
    reason: str = ""
    rounds: list[dict[str, Any]] = field(default_factory=list)
    updated_at: str = ""


@dataclass
class Hooks:
    say: Callable[[str], None] = print
    read_reply: Callable[[], str] = relay.read_reply
    echo: bool = False


def run_path(root: Path, run: str) -> Path:
    return root / ".pair" / run


def save(root: Path, st: State) -> None:
    d = run_path(root, st.run)
    d.mkdir(parents=True, exist_ok=True)
    st.updated_at = datetime.now(UTC).isoformat(timespec="seconds")
    tmp = d / "state.json.tmp"
    tmp.write_text(json.dumps(asdict(st), indent=2), encoding="utf-8")
    os.replace(tmp, d / "state.json")


def load(root: Path, run: str) -> State:
    data = json.loads((run_path(root, run) / "state.json").read_text(encoding="utf-8"))
    return State(**data)


def latest_run(root: Path) -> str | None:
    d = root / ".pair"
    runs = sorted(p.name for p in d.iterdir() if (p / "state.json").exists()) if d.exists() else []
    return runs[-1] if runs else None


def _round(st: State) -> Round:
    while len(st.rounds) < st.round:
        st.rounds.append(asdict(Round(len(st.rounds) + 1)))
    return Round(**st.rounds[st.round - 1])


def _store(st: State, r: Round) -> None:
    st.rounds[st.round - 1] = asdict(r)


def _stop(root: Path, st: State, status: str, reason: str, h: Hooks) -> int:
    st.status, st.reason = status, reason
    save(root, st)
    (run_path(root, st.run) / "summary.md").write_text(
        f"# {st.run}: {status}\n\n{reason}\n\nRounds: {len(st.rounds)}\n", encoding="utf-8"
    )
    h.say(f"[pair] {status}: {reason}")
    return DONE if status == "approved" else STOPPED


def _role(root: Path, cfg: Config, kind: str, prompt: str, rdir: Path, name: str, h: Hooks) -> tuple[str | None, str]:
    """Output text of a role, or (None, reason) when it failed. A relay role goes through the clipboard and stdin."""
    role = cfg.planner if kind == "planner" else cfg.executor
    prompt_file = rdir / f"{name}-prompt.md"
    rdir.mkdir(parents=True, exist_ok=True)
    prompt_file.write_text(prompt, encoding="utf-8")
    if role.agent == "relay":
        packet = rdir / f"{name}-packet.md"
        packet.write_text(prompt, encoding="utf-8")
        where = "the clipboard" if relay.copy_to_clipboard(prompt) else str(packet)
        h.say(
            f"[pair] relay: the {name} packet is on {where}. Paste it into your chat, then paste the reply here and finish with Ctrl-D (Ctrl-Z, Enter on Windows):"
        )
        reply = h.read_reply()
        (rdir / f"{name}.md").write_text(reply, encoding="utf-8")
        return (reply, "") if reply.strip() else (None, f"no {name} reply was pasted")
    argv = argv_for(role, kind, prompt, str(prompt_file))
    res = run_role(argv, root, rdir / f"{name}.md", cfg.role_timeout_minutes * 60, h.echo)
    if res.timed_out:
        return None, f"the {name} timed out after {cfg.role_timeout_minutes} minutes and was killed"
    if res.exit_code != 0:
        return None, f"the {name} exited with code {res.exit_code}; see {rdir / (name + '.md')}"
    return res.output, ""


def execute_run(root: Path, cfg: Config, st: State, h: Hooks | None = None) -> int:
    h = h or Hooks()
    while True:
        if st.round > cfg.max_rounds:
            return _stop(
                root, st, "stopped", f"reached max_rounds ({cfg.max_rounds}) without an approved, passing round", h
            )
        r = _round(st)
        rdir = run_path(root, st.run) / f"round-{st.round}"
        earlier = [Round(**x) for x in st.rounds[: st.round - 1]]
        if st.phase == "plan":
            h.say(f"[pair] round {st.round}: planner")
            before = guard.fingerprint(root)
            out, why = _role(root, cfg, "planner", prompts.plan_prompt(st.request, earlier), rdir, "plan", h)
            if out is None:
                return _stop(root, st, "stopped", why, h)
            if guard.fingerprint(root) != before:
                return _stop(
                    root,
                    st,
                    "aborted",
                    "the planner changed files although it is read-only; inspect with `git status` and `git diff`",
                    h,
                )
            r.plan = out
            st.phase = "execute"
        elif st.phase == "execute":
            h.say(f"[pair] round {st.round}: executor")
            out, why = _role(
                root, cfg, "executor", prompts.execute_prompt(st.request, earlier, r.plan), rdir, "execute", h
            )
            if out is None:
                return _stop(root, st, "stopped", why, h)
            st.phase = "verify"
        elif st.phase == "verify":
            h.say(f"[pair] round {st.round}: capturing the diff and running verify")
            evidence.capture_diff(root, st.base, rdir / "diff.patch")
            v = evidence.run_verify(cfg.verify, root, rdir / "verify.txt", cfg.verify_timeout_minutes * 60)
            r.verify_ok, r.verify_tail = v.ok, v.tail
            st.phase = "review"
        else:
            h.say(f"[pair] round {st.round}: reviewer")
            diff = (rdir / "diff.patch").read_text(encoding="utf-8")
            before = guard.fingerprint(root)
            out, why = _role(
                root,
                cfg,
                "planner",
                prompts.review_prompt(st.request, [*earlier, r], r.plan, diff, bool(r.verify_ok), r.verify_tail),
                rdir,
                "review",
                h,
            )
            if out is None:
                return _stop(root, st, "stopped", why, h)
            if guard.fingerprint(root) != before:
                return _stop(root, st, "aborted", "the reviewer changed files although it is read-only", h)
            v2 = verdict.parse(out)
            r.verdict = {"approve": "APPROVE", "changes": "CHANGES", "invalid": "INVALID"}[v2.kind]
            r.changes = (
                v2.changes
                if v2.kind == "changes"
                else (
                    ["The reviewer's reply did not start with a VERDICT line; review the diff again."]
                    if v2.kind == "invalid"
                    else []
                )
            )
            _store(st, r)
            if v2.kind == "approve" and r.verify_ok:
                return _stop(
                    root, st, "approved", f"round {st.round}: reviewer approved and the verify command passed", h
                )
            h.say(
                f"[pair] round {st.round}: {'approved but verify failed' if v2.kind == 'approve' else 'changes requested'}; starting round {st.round + 1}"
            )
            st.round += 1
            st.phase = "plan"
        _store(st, r)
        save(root, st)
