"""Command-line interface."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

from . import __version__, core

UNITS = {"": 1, "k": 1024, "m": 1024**2, "g": 1024**3, "t": 1024**4}


def parse_size(text: str) -> int:
    match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*([kmgt]?)(?:i?b)?", text.strip(), re.IGNORECASE)
    if not match:
        raise argparse.ArgumentTypeError(f"not a size: {text!r} (try 500, 10K, 1.5M or 2G)")
    return int(float(match[1]) * UNITS[match[2].lower()])


def parse_extensions(text: str) -> list[str]:
    found = ["." + part.strip().lstrip(".").lower() for part in text.split(",") if part.strip(" .")]
    if not found:
        raise argparse.ArgumentTypeError("expected extensions such as jpg,png")
    return found


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="dupesweep",
        description="Find files with identical contents and show the space they waste. "
        "Nothing is deleted unless you pass --delete and confirm.",
    )
    parser.add_argument("paths", nargs="+", metavar="PATH", help="directories to scan")
    parser.add_argument(
        "--min-size",
        type=parse_size,
        default=1,
        metavar="SIZE",
        help="ignore smaller files, e.g. 100K or 5M (default: 1 byte, skips empty files)",
    )
    parser.add_argument(
        "--ext",
        action="append",
        type=parse_extensions,
        metavar="LIST",
        help="only these extensions, e.g. jpg,png (repeatable)",
    )
    parser.add_argument(
        "--exclude",
        action="append",
        default=[],
        metavar="GLOB",
        help="skip matching names or paths, e.g. node_modules (repeatable)",
    )
    parser.add_argument("--hidden", action="store_true", help="include hidden files and folders")
    parser.add_argument(
        "--follow-symlinks", action="store_true", help="follow symlinks (report only)"
    )
    parser.add_argument(
        "--keep",
        choices=core.KEEP_STRATEGIES,
        default="oldest",
        help="which copy of each set to keep (default: oldest)",
    )
    parser.add_argument("--json", action="store_true", help="print JSON")
    parser.add_argument(
        "--delete", action="store_true", help="delete the duplicates after confirmation"
    )
    parser.add_argument(
        "--move-to",
        metavar="DIR",
        help="move the duplicates into DIR (keeping their folder layout) "
        "after confirmation, instead of deleting them",
    )
    parser.add_argument(
        "-y", "--yes", action="store_true", help="do not ask (with --delete or --move-to)"
    )
    parser.add_argument("--version", action="version", version=f"dupesweep {__version__}")
    return parser


def human(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    value = float(size)
    for unit in ("KB", "MB", "GB", "TB"):
        value /= 1024
        if value < 1024 or unit == "TB":
            break
    return f"{value:.1f} {unit}"


def plural(count: int, word: str) -> str:
    return f"{count:,} {word}{'' if count == 1 else 's'}"


def clean(path: str) -> str:
    """Keep control characters in file names from reaching the terminal."""
    return "".join(c if c.isprintable() else "?" for c in path)


def format_report(report: core.Report) -> str:
    lines = []
    for group in report.groups:
        copies = 1 + len(group.duplicates) + len(group.linked)
        lines.append(f"{human(group.size)} x {copies}  ({human(group.reclaimable)} reclaimable)")
        lines.append(f"  keep  {clean(group.keep.path)}")
        lines.extend(f"  dup   {clean(f.path)}" for f in group.duplicates)
        lines.extend(f"  link  {clean(f.path)}  (hard-linked, left alone)" for f in group.linked)
        lines.append("")
    lines.append(
        f"Scanned {plural(report.files_scanned, 'file')}. "
        f"{plural(len(report.groups), 'duplicate set')}, "
        f"{human(report.reclaimable)} reclaimable."
    )
    return "\n".join(lines)


def as_json(report: core.Report, deleted, errors, aborted: bool, moved=()) -> str:
    return json.dumps(
        {
            "files_scanned": report.files_scanned,
            "reclaimable_bytes": report.reclaimable,
            "groups": [
                {
                    "size": g.size,
                    "sha256": g.sha256,
                    "reclaimable_bytes": g.reclaimable,
                    "keep": g.keep.path,
                    "duplicates": [f.path for f in g.duplicates],
                    "linked": [f.path for f in g.linked],
                }
                for g in report.groups
            ],
            "deleted": [f.path for f in deleted],
            "moved": [{"from": f.path, "to": target} for f, target in moved],
            "freed_bytes": sum(f.size for f in deleted),
            "aborted": aborted,
            "errors": [{"path": path, "error": why} for path, why in errors],
        },
        indent=2,
    )


def confirm(count: int, size: int, action: str = "Permanently delete") -> bool:
    """Ask on stderr; anything but "y" or "yes" (including end of input) is no."""
    question = f"{action} {plural(count, 'file')} ({human(size)})? [y/N] "
    print(question, end="", file=sys.stderr, flush=True)
    reply = sys.stdin.readline()
    if not reply.endswith("\n"):
        print(file=sys.stderr)
    return reply.strip().lower() in ("y", "yes")


def usage_problem(args) -> str | None:
    for path in args.paths:
        if not os.path.exists(path):
            return f"no such file or directory: {path}"
    if args.delete and args.move_to:
        return "--delete and --move-to cannot be combined"
    if args.yes and not (args.delete or args.move_to):
        return "--yes only makes sense with --delete or --move-to"
    if args.delete or args.move_to:
        verb = "delete" if args.delete else "move"
        if args.follow_symlinks:
            flag = "--delete" if args.delete else "--move-to"
            return f"{flag} cannot be combined with --follow-symlinks"
        for path in args.paths:
            reason = core.unsafe_root(path)
            if reason:
                return f"refusing to {verb} under {path}: {reason}"
    if args.move_to:
        if os.path.exists(args.move_to) and not os.path.isdir(args.move_to):
            return f"--move-to is not a directory: {args.move_to}"
        destination = os.path.realpath(args.move_to)
        for path in args.paths:
            root = os.path.realpath(path)
            if destination == root or destination.startswith(root + os.sep):
                return f"--move-to must not be inside a scanned path: {args.move_to}"
    return None


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    problem = usage_problem(args)
    if problem:
        print(f"dupesweep: {problem}", file=sys.stderr)
        return 2
    try:
        return run(args)
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        return 130


def run(args) -> int:
    report = core.find_duplicates(
        args.paths,
        keep=args.keep,
        min_size=args.min_size,
        extensions=frozenset(e for group in args.ext or [] for e in group),
        exclude=tuple(args.exclude),
        hidden=args.hidden,
        follow_symlinks=args.follow_symlinks,
    )
    count = sum(len(g.duplicates) for g in report.groups)
    deleted, moved, errors, aborted = [], [], list(report.errors), False

    if not args.json:
        print(format_report(report), flush=True)
    for path, why in errors:
        print(f"could not read {clean(path)}: {why}", file=sys.stderr)

    if (args.delete or args.move_to) and count:
        # With --json the listing is not on screen yet, so show it before asking.
        if args.json and not args.yes:
            print(format_report(report), file=sys.stderr)
        action = (
            "Permanently delete" if args.delete else f"Move to {clean(args.move_to)}:"
        )
        if args.yes or confirm(count, report.reclaimable, action):
            if args.delete:
                deleted, failures = core.delete_duplicates(report.groups)
            else:
                moved, failures = core.move_duplicates(report.groups, args.move_to)
            errors += failures
            verb = "deleted" if args.delete else "moved"
            for path, why in failures:
                print(f"not {verb}: {clean(path)}: {why}", file=sys.stderr)
        else:
            aborted = True
            print("Aborted; nothing was deleted or moved.", file=sys.stderr)

    if args.json:
        print(as_json(report, deleted, errors, aborted, moved))
    elif deleted:
        print(f"Deleted {plural(len(deleted), 'file')}, freed {human(sum(f.size for f in deleted))}.")
    elif moved:
        print(f"Moved {plural(len(moved), 'file')} to {clean(args.move_to)}.")
    elif count and not (args.delete or args.move_to):
        print('Nothing was deleted. Run again with --delete to remove the "dup" files.')

    incomplete = (args.delete or args.move_to) and len(deleted) + len(moved) < count
    return 1 if incomplete else 0
