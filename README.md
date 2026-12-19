# model-pair-workflow: plan with one AI model, code with another, review on the real diff

```
model-pair init                                   # pair.toml
model-pair run "Add rate limiting to the login endpoint"      # or a file, or - for stdin
model-pair run "..." --dry-run                    # show the argv for every role, spawn nothing
model-pair status        model-pair resume        model-pair packet     model-pair adapters
```

`pair.toml`:

```toml
verify = ["npm", "test"]
max_rounds = 4
[planner]    # plans and reviews
agent = "claude"        # claude | codex | gemini | relay | custom
[executor]
agent = "codex"
```

- **Local only.** Roles are local CLI processes (or a copy-paste relay). No tunnel, no OAuth, no public URL, no listener.
- **Any pair.** Claude plans and Codex codes, Gemini reviews Claude, or your own `custom` argv with `{prompt}` / `{prompt_file}`.
- **The request travels verbatim.** Every planner, executor and reviewer prompt starts with your original request, then the earlier rounds.
- **Review on evidence the orchestrator captured.** `git diff` against the starting commit and the `verify` command's exit code and output tail. Done = reviewer's first line is exactly `VERDICT: APPROVE` **and** verify exits 0; otherwise the requested changes (or the failing output) go into the next round.
- **Read-only is checked.** `claude --permission-mode plan` and `codex exec --sandbox read-only` where they exist, plus a git fingerprint before and after every planner and reviewer call: a role that changed files aborts the run.
- **Relay for a web chat.** `agent = "relay"` writes a size-capped packet (deny list for `.env*`, keys and `.pairignore`), copies it to the clipboard (or leaves a file) and reads your pasted reply from stdin.
- Everything lives in `.pair/<run>/` (`request.md`, `round-N/plan.md`, `diff.patch`, `verify.txt`, `review.md`, `state.json`); there is no TUI. Never commits, pushes or opens PRs.

Exit codes: 0 approved, 1 stopped (max rounds, role failure, planner changed files), 2 usage/config, 3 agent not on PATH, 4 dirty tree, 130 Ctrl+C.

## Limits

- Only exercised with fakes so far; the argv templates follow the agents' current help (claude 2.1, codex-cli 0.45) and Gemini has no read-only flag, so only the fingerprint guards it.
- Codex's `exec` prints progress as well as the answer, so its plans and reviews contain extra lines.
- The reviewer is the planner agent; a third model cannot be added in v0.1.

MIT licensed.
