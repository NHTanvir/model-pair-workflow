"""Prompt builders. The user's original request always comes first, word for word, in every prompt of every round."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Round:
    n: int
    plan: str = ""
    verify_tail: str = ""
    verify_ok: bool | None = None
    verdict: str = ""
    changes: list[str] = field(default_factory=list)


def header(request: str) -> str:
    return f"# Original request (verbatim)\n\n{request.strip()}\n"


def history(rounds: list[Round]) -> str:
    if not rounds:
        return ""
    parts = ["# Earlier rounds"]
    for r in rounds:
        parts.append(
            f"## Round {r.n}\nPlan:\n{r.plan.strip() or '(none)'}\nVerify: {'passed' if r.verify_ok else 'FAILED'}\nReview verdict: {r.verdict or '(none)'}"
        )
        if r.changes:
            parts.append("Changes requested:\n" + "\n".join(f"- {c}" for c in r.changes))
    return "\n\n".join(parts) + "\n"


def plan_prompt(request: str, rounds: list[Round]) -> str:
    return f"{header(request)}\n{history(rounds)}\n# Your role: planner\n\nYou are read-only: do not create, edit or delete any file. Write a short numbered plan for the next round of implementation, covering anything the earlier rounds left undone. Name the files to touch and how to check the result.\n"


def execute_prompt(request: str, rounds: list[Round], plan: str) -> str:
    last = rounds[-1] if rounds else None
    fixes = ""
    if last and last.changes:
        fixes += "\n# Fix these first (from the reviewer)\n" + "\n".join(f"- {c}" for c in last.changes) + "\n"
    if last and last.verify_ok is False:
        fixes += f"\n# The verify command failed last round. Output tail:\n\n{last.verify_tail}\n"
    return f"{header(request)}\n# Plan to implement\n\n{plan.strip()}\n{fixes}\n# Your role: executor\n\nImplement the plan in this repository. Do not commit. Run the project's tests before you stop.\n"


def review_prompt(request: str, rounds: list[Round], plan: str, diff: str, verify_ok: bool, verify_tail: str) -> str:
    return (
        f"{header(request)}\n{history(rounds[:-1])}\n# Plan for this round\n\n{plan.strip()}\n\n"
        f"# Evidence captured by the orchestrator (not by the executor)\n\n## git diff against the starting commit\n\n```diff\n{diff}\n```\n\n"
        f"## Verify command: {'PASSED' if verify_ok else 'FAILED'}\n\n```\n{verify_tail}\n```\n\n"
        "# Your role: reviewer\n\nYou are read-only. Review the diff against the original request. Reply in exactly this form:\n\n"
        "VERDICT: APPROVE   (or)   VERDICT: CHANGES\n\nThe first line must be the verdict and nothing else. If you request changes, follow with:\n\nChanges requested:\n- one specific change per line\n"
    )
