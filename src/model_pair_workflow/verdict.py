"""A strict reader of the reviewer's reply: the first non-empty line must be exactly the verdict."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Verdict:
    kind: str  # approve | changes | invalid
    changes: list[str] = field(default_factory=list)
    raw_first_line: str = ""


def parse(text: str) -> Verdict:
    lines = [ln.rstrip() for ln in text.strip().splitlines()]
    first = next((ln for ln in lines if ln.strip()), "")
    if first == "VERDICT: APPROVE":
        return Verdict("approve", [], first)
    if first == "VERDICT: CHANGES":
        changes: list[str] = []
        in_list = False
        for ln in lines[lines.index(first) + 1 :]:
            if ln.strip().lower().startswith("changes requested"):
                in_list = True
            elif in_list and ln.strip().startswith(("- ", "* ")):
                changes.append(ln.strip()[2:].strip())
        if not changes:
            body = "\n".join(lines[lines.index(first) + 1 :]).strip()
            changes = (
                [body]
                if body
                else ["The reviewer asked for changes but listed none; re-read the diff against the request."]
            )
        return Verdict("changes", changes, first)
    return Verdict("invalid", [], first)
