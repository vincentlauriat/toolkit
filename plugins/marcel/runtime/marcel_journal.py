"""Run journal and state of a Marcel run: the single source of truth of the control room."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

try:
    import fcntl
except ImportError:  # Windows: best effort, no lock
    fcntl = None

MARCEL_DIR = ".marcel"
JOURNAL = "journal.jsonl"
STATE = "state.json"
LOCK = "journal.lock"
KINDS = ("fact", "narration")


def _now(timespec: str = "seconds") -> str:
    return datetime.now(timezone.utc).isoformat(timespec=timespec).replace("+00:00", "Z")


@contextmanager
def _locked(project: Path):
    """Exclusive lock over writes. Not reentrant: never nest it."""
    with open(project / MARCEL_DIR / LOCK, "a") as lock:
        if fcntl:
            fcntl.flock(lock, fcntl.LOCK_EX)
        yield  # closing the file releases the lock


def load_state(project: Path) -> dict | None:
    """State whatever its status; None if missing or corrupt. Never raises."""
    try:
        state = json.loads((Path(project) / MARCEL_DIR / STATE).read_bytes())
    except (OSError, ValueError):
        return None
    return state if isinstance(state, dict) else None


def active_state(project: Path) -> dict | None:
    state = load_state(project)
    return state if state and state.get("status") == "active" else None


def _require_state(project: Path) -> dict:
    state = load_state(project)
    if state is None:
        raise RuntimeError(f"no readable Marcel run in {project}")
    return state


def _write_state(project: Path, state: dict) -> None:
    fd, tmp = tempfile.mkstemp(dir=project / MARCEL_DIR, prefix=STATE, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(state, fh)
        os.replace(tmp, project / MARCEL_DIR / STATE)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _ignore_marcel_dir(project: Path) -> None:
    ignore = project / ".gitignore"
    if not ignore.exists() and not (project / ".git").exists():
        return
    content = ignore.read_bytes() if ignore.exists() else b""
    line = f"{MARCEL_DIR}/".encode()
    if line in content.splitlines():
        return
    separator = b"\n" if content and not content.endswith(b"\n") else b""
    with ignore.open("ab") as fh:
        fh.write(separator + line + b"\n")


def init_run(project: Path, lang: str, mode: str, specs_dir: str = "docs/specs") -> dict:
    """Start a run, or return the active one unchanged. A non-active run is replaced."""
    project = Path(project)
    (project / MARCEL_DIR).mkdir(parents=True, exist_ok=True)
    with _locked(project):
        _ignore_marcel_dir(project)
        state = active_state(project)
        if state:
            return state
        state = {
            "version": 1, "status": "active", "chapter": 1, "lang": lang, "mode": mode,
            "specs_dir": specs_dir, "test_command": None, "started_at": _now(), "server": None,
        }
        (project / MARCEL_DIR / JOURNAL).write_bytes(b"")
        _write_state(project, state)
    return state


def update_state(project: Path, **changes) -> dict:
    project = Path(project)
    _require_state(project)
    with _locked(project):
        state = {**_require_state(project), **changes}
        _write_state(project, state)
    return state


def read(project: Path, since: int = 0) -> list[dict]:
    try:
        raw = (Path(project) / MARCEL_DIR / JOURNAL).read_bytes()
    except FileNotFoundError:
        return []
    entries = []
    for line in raw.splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict) and isinstance(entry.get("seq"), int) and entry["seq"] > since:
            entries.append(entry)
    return entries


def append(project: Path, kind: str, type: str, data: dict) -> dict:
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {KINDS}, got {kind!r}")
    project = Path(project)
    _require_state(project)
    journal = project / MARCEL_DIR / JOURNAL
    with _locked(project):
        entry = {
            "seq": max((e["seq"] for e in read(project)), default=0) + 1,
            "ts": _now("milliseconds"), "kind": kind, "type": type,
            "chapter": _require_state(project).get("chapter"), "data": data,
        }
        line = (json.dumps(entry) + "\n").encode()
        with journal.open("a+b", buffering=0) as fh:
            # isolate the leftover of a crashed write on its own line
            if fh.seek(0, os.SEEK_END):
                fh.seek(-1, os.SEEK_END)
                if fh.read(1) != b"\n":
                    line = b"\n" + line
            fh.write(line)
    return entry


_HIDDEN = "•••"
_QUOTED = r""""(?:\\.|[^"\\])*(?:"|$)|'[^']*(?:'|$)"""  # an unterminated quote runs to the end
_REDACTIONS = [
    # Bearer first, so that `Authorization=Bearer x` does not leave x behind
    (re.compile(r"""\b(Bearer\s+)(?:"[^"]*"|'[^']*'|[^\s"']+)""", re.I), r"\1" + _HIDDEN),
    (re.compile(
        r"(?<![A-Za-z0-9_\-])([A-Za-z0-9_\-]*(?:KEY|TOKEN|SECRET|PASSWORD|PASSWD|PWD|AUTH|CREDENTIAL)[A-Za-z0-9_\-]*=)"
        rf"""(?:{_QUOTED}|[^\s"';&|]+)""", re.I), r"\1" + _HIDDEN),
    (re.compile(
        r"(--(?:password|token|secret)(?:=|\s+(?!--)))"
        rf"""(?:{_QUOTED}|[^\s"';&|]+)""", re.I), r"\1" + _HIDDEN),
    (re.compile(r"[A-Za-z0-9_\-]{32,}"), _HIDDEN),
]


def redact(command: str) -> str:
    """Hide secret-looking values of a shell command before it is journaled."""
    for pattern, replacement in _REDACTIONS:
        command = pattern.sub(replacement, command)
    return command


def _json_object(text: str) -> dict:
    value = json.loads(text)
    if not isinstance(value, dict):
        raise argparse.ArgumentTypeError("expected a JSON object")
    return value


def _assignment(text: str) -> tuple:
    key, separator, raw = text.partition("=")
    if not key or not separator:
        raise argparse.ArgumentTypeError(f"expected KEY=VALUE, got {text!r}")
    try:
        return key, json.loads(raw)
    except ValueError:
        return key, raw


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="marcel_journal.py")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--project", required=True, type=Path)
    commands = parser.add_subparsers(dest="command", required=True)

    def command(name):
        return commands.add_parser(name, parents=[common])

    init = command("init")
    init.add_argument("--lang", required=True)
    init.add_argument("--mode", required=True)
    init.add_argument("--specs-dir", default="docs/specs")
    narrate = command("narrate")
    narrate.add_argument("type")
    narrate.add_argument("--data", required=True, type=_json_object)
    command("chapter").add_argument("n", type=int)
    command("set").add_argument("changes", nargs="+", type=_assignment, metavar="KEY=VALUE")
    command("status")
    args = parser.parse_args(argv)

    try:
        if args.command == "init":
            result = init_run(args.project, args.lang, args.mode, args.specs_dir)
        elif args.command == "narrate":
            result = append(args.project, "narration", args.type, args.data)
        elif args.command == "chapter":
            update_state(args.project, chapter=args.n)
            result = append(args.project, "narration", "chapter", {"n": args.n})
        elif args.command == "set":
            result = update_state(args.project, **dict(args.changes))
        else:
            result = load_state(args.project)
    except RuntimeError as error:
        parser.error(str(error))
    print(json.dumps(result))


if __name__ == "__main__":
    sys.exit(main())
