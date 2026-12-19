"""model-pair: init | run | resume | status | packet | adapters"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime
from importlib import resources
from pathlib import Path

from . import __version__, adapters, config, evidence, guard, loop, relay
from .adapters import argv_for
from .config import ConfigError

EXIT_OK, EXIT_STOPPED, EXIT_USAGE, EXIT_MISSING, EXIT_DIRTY, EXIT_INTERRUPTED = 0, 1, 2, 3, 4, 130


def cmd_init(args: argparse.Namespace) -> int:
    dest = Path(args.dir) / "pair.toml"
    if dest.exists() and not args.force:
        print(f"{dest} exists; use --force to overwrite")
        return EXIT_OK
    dest.write_text(
        (resources.files("model_pair_workflow") / "templates" / "pair.toml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    print(f"wrote {dest}")
    return EXIT_OK


def cmd_adapters(_: argparse.Namespace) -> int:
    print("\n".join(adapters.describe()))
    return EXIT_OK


def cmd_status(args: argparse.Namespace) -> int:
    root = Path(args.dir).resolve()
    name = args.run or loop.latest_run(root)
    if not name:
        print("no runs yet in this folder")
        return EXIT_OK
    st = loop.load(root, name)
    print(
        f"run {st.run}: {st.status}{' (' + st.reason + ')' if st.reason else ''}\nnext: round {st.round}, phase {st.phase}"
    )
    for r in st.rounds:
        print(
            f"  round {r['n']}: verify {'passed' if r['verify_ok'] else 'FAILED' if r['verify_ok'] is False else '-'}, verdict {r['verdict'] or '-'}"
        )
    return EXIT_OK


def prepare(args: argparse.Namespace) -> tuple[Path, config.Config]:
    root = Path(args.dir).resolve()
    return root, config.load(root / "pair.toml")


def check_agents(cfg: config.Config) -> int:
    for kind, role in (("planner", cfg.planner), ("executor", cfg.executor)):
        if not adapters.installed(role, kind):
            argv = argv_for(role, kind, "", "")
            print(
                f"error: the {kind} agent '{role.agent}' is not on PATH ({argv[0] if argv else '?'}). See: model-pair adapters",
                file=sys.stderr,
            )
            return EXIT_MISSING
    return EXIT_OK


def cmd_run(args: argparse.Namespace) -> int:
    root, cfg = prepare(args)
    request = args.request
    if request == "-":
        request = sys.stdin.read()
    elif Path(request).is_file():
        request = Path(request).read_text(encoding="utf-8")
    if not request.strip():
        print("error: the request is empty", file=sys.stderr)
        return EXIT_USAGE
    if args.dry_run:
        print("dry run: nothing is spawned or written.")
        for name, kind, role in (
            ("plan", "planner", cfg.planner),
            ("execute", "executor", cfg.executor),
            ("review", "planner", cfg.planner),
        ):
            argv = (
                argv_for(role, kind, "<prompt>", f".pair/<run>/round-1/{name}-prompt.md")
                if role.agent != "relay"
                else ["(relay: clipboard and stdin)"]
            )
            print(f"{name:<8} {' '.join(argv)}")
        print(f"verify   {' '.join(cfg.verify)}")
        return EXIT_OK
    if (code := check_agents(cfg)) != EXIT_OK:
        return code
    if not guard.is_repo(root):
        print(
            "error: this folder is not a git repository; the review needs a diff against a starting commit",
            file=sys.stderr,
        )
        return EXIT_USAGE
    if not args.allow_dirty and (d := guard.dirty(root)):
        print("error: uncommitted changes would be mixed into the reviewed diff:", file=sys.stderr)
        print("\n".join(f"  {x}" for x in d[:8]), file=sys.stderr)
        print("Commit or stash them, or pass --allow-dirty.", file=sys.stderr)
        return EXIT_DIRTY
    name = args.name or datetime.now().strftime("%Y%m%d-%H%M%S")
    st = loop.State(run=name, request=request, base=guard.head(root))
    (loop.run_path(root, name)).mkdir(parents=True, exist_ok=True)
    (loop.run_path(root, name) / "request.md").write_text(request, encoding="utf-8")
    loop.save(root, st)
    try:
        return loop.execute_run(root, cfg, st, loop.Hooks(echo=args.verbose))
    except KeyboardInterrupt:
        loop.save(root, st)
        print("[pair] interrupted; state saved. Continue with: model-pair resume")
        return EXIT_INTERRUPTED


def cmd_resume(args: argparse.Namespace) -> int:
    root, cfg = prepare(args)
    name = args.run or loop.latest_run(root)
    if not name:
        print("error: no run to resume", file=sys.stderr)
        return EXIT_USAGE
    st = loop.load(root, name)
    if st.status in ("approved",):
        print(f"run {name} is already approved")
        return EXIT_OK
    st.status, st.reason = "running", ""
    if (code := check_agents(cfg)) != EXIT_OK:
        return code
    try:
        return loop.execute_run(root, cfg, st, loop.Hooks(echo=args.verbose))
    except KeyboardInterrupt:
        loop.save(root, st)
        return EXIT_INTERRUPTED


def cmd_packet(args: argparse.Namespace) -> int:
    """A relay packet for the current run: request, latest plan, the diff against the base, and excerpts of changed files."""
    root, cfg = prepare(args)
    name = args.run or loop.latest_run(root)
    if not name:
        print("error: no run yet; start one with `run`", file=sys.stderr)
        return EXIT_USAGE
    st = loop.load(root, name)
    diff = evidence.capture_diff(root, st.base, loop.run_path(root, name) / "packet-diff.patch")
    changed = [
        root / p for p in (guard.git(root, "diff", "--name-only", st.base, "--", ".", ":(exclude).pair") or "").split()
    ]
    plan = st.rounds[-1]["plan"] if st.rounds else ""
    text = relay.build_packet(st.request, plan, diff, changed, root, cfg.packet_chars)
    out = loop.run_path(root, name) / "packet.md"
    out.write_text(text, encoding="utf-8")
    print(
        f"packet: {out} ({len(text)} characters)"
        + (" and copied to the clipboard" if relay.copy_to_clipboard(text) else "")
    )
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="model-pair", description="Plan with one model, code with another, review on the real diff."
    )
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(s: argparse.ArgumentParser) -> None:
        s.add_argument("--dir", default=".", help="project folder (default: current)")

    i = sub.add_parser("init")
    common(i)
    i.add_argument("--force", action="store_true")
    i.set_defaults(fn=cmd_init)
    r = sub.add_parser("run", help="run a request: text, a file path, or - for stdin")
    common(r)
    r.add_argument("request")
    r.add_argument("--name")
    r.add_argument("--dry-run", action="store_true")
    r.add_argument("--allow-dirty", action="store_true")
    r.add_argument("-v", "--verbose", action="store_true", help="echo each role's output")
    r.set_defaults(fn=cmd_run)
    rs = sub.add_parser("resume")
    common(rs)
    rs.add_argument("run", nargs="?")
    rs.add_argument("-v", "--verbose", action="store_true")
    rs.set_defaults(fn=cmd_resume)
    st = sub.add_parser("status")
    common(st)
    st.add_argument("run", nargs="?")
    st.set_defaults(fn=cmd_status)
    pk = sub.add_parser("packet", help="write a relay packet for a web chat")
    common(pk)
    pk.add_argument("run", nargs="?")
    pk.set_defaults(fn=cmd_packet)
    sub.add_parser("adapters").set_defaults(fn=cmd_adapters)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return int(args.fn(args))
    except ConfigError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_USAGE


if __name__ == "__main__":
    raise SystemExit(main())
