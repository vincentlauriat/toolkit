"""Claude Code hook: record real tool and agent events of an active Marcel run as facts.

Installed for every user of the plugin: it stays silent, always exits 0 and never breaks a session.
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

FILE_TOOLS = ("Write", "Edit", "MultiEdit")

# a Python interpreter in command position, up to the script it runs
PYTHON_RUN = (
    r"(?:^|[;&|(\n])\s*(?:\w+=\S*\s+)*"  # start of a command, after its environment variables
    r"(?:[^\s;&|]*/)?python(?:\d(?:\.\d+)?)?\s+"
    r"(?:-[WX]\s+\S+\s+|-[bBdEhiIOPqsSuv]+\s+)*"  # interpreter options; -c and -m run something else
)
# check.py run by it; reading or naming the file proves nothing
CHECK_RUN = re.compile(
    PYTHON_RUN +
    r"""(?:"(?:[^"]*/)?check\.py"|'(?:[^']*/)?check\.py'|(?:[^\s;&|"']*/)?check\.py)"""
    r"(?=$|[\s;&|)<>])"
)
# Marcel's own control room scripts; their path may be only partly quoted ("dir"/../runtime/x.py)
ROOM_SCRIPT = r"marcel_(?:journal|server)\.py"
ROOM_RUN = re.compile(
    PYTHON_RUN +
    rf"""(?:"(?:[^"]*/)?{ROOM_SCRIPT}"|'(?:[^']*/)?{ROOM_SCRIPT}'"""  # wholly quoted path
    rf"""|(?:(?:"[^"]*"|'[^']*'|[^\s;&|"'])*?/)?{ROOM_SCRIPT})"""
    r"(?=$|[\s;&|)<>])"
)
# a heredoc body is data, not commands (the opening line is kept)
HEREDOC = re.compile(r"""((?<!<)<<(?!<)-?[ \t]*\\?(["']?)([\w-]+)\2[^\n]*\n).*?(?:^\t*\3$|\Z)""",
                     re.M | re.S)


def fields(payload: dict) -> dict:
    """The only place that knows the hook payload schema."""
    tool_input = payload.get("tool_input")
    tool_input = tool_input if isinstance(tool_input, dict) else {}
    response = payload.get("tool_response")
    response = response if isinstance(response, dict) else {}
    event = payload.get("hook_event_name")

    exit_code, ok, output = None, False, ""
    if event == "PostToolUseFailure":
        output = str(payload.get("error") or "")
        first_line = re.match(r"Exit code (\d+)[^\n]*\n?", output)
        if first_line:
            exit_code, output = int(first_line[1]), output[first_line.end():]
    elif event == "PostToolUse":
        # no exit code here: the event itself means success, unless the command was interrupted
        if not response.get("interrupted"):
            exit_code, ok = 0, True
        output = f"{response.get('stdout') or ''}\n{response.get('stderr') or ''}"

    return {
        "event": event, "tool": payload.get("tool_name"),
        "agent_id": payload.get("agent_id"), "agent_type": payload.get("agent_type"),
        "command": tool_input.get("command"),
        "background": bool(tool_input.get("run_in_background")), "file_path": tool_input.get("file_path"),
        "exit_code": exit_code, "ok": ok, "output": output,
    }


def runs_room(command: str) -> bool:
    return bool(ROOM_RUN.search(HEREDOC.sub(r"\1", command)))


def tag(command: str, test_command: str | None) -> str:
    if CHECK_RUN.search(HEREDOC.sub(r"\1", command)):
        return "check"
    if test_command and test_command in command:
        return "test"
    return "other"


def runner_counts(output: str) -> tuple | None:
    """(passed, failed) of a unittest, pytest, Jest or Vitest summary line."""
    unittest = re.findall(r"^Ran (\d+) tests? in .*\n\s*(OK|FAILED)\b(?: \((.*)\))?", output, re.M)
    if unittest:
        total, status, details = unittest[-1]
        detail = {name: int(n) for name, n in re.findall(r"([a-z ]+)=(\d+)(?:, )?", details)}
        failed = detail.get("failures", 0) + detail.get("errors", 0)
        if status == "FAILED":
            failed = max(1, failed)
        passed = int(total) - failed - detail.get("skipped", 0)  # negative with failing subtests
        return max(0, passed), failed
    # pytest ends with "N failed, N passed, N errors in 0.1s"; Jest and Vitest also count suites
    # and snapshots: their "Tests" line is the one that matters
    lines = (re.findall(r"^(?:=+ )?\d+ (?:failed|passed|skipped|errors?)\b.* in \d[\d.]*s\b.*$",
                        output, re.M)
             or re.findall(r"^[ \t]*Tests:?[ \t]+\d+ (?:failed|passed|skipped|todo)\b.*$", output, re.M))
    if not lines:
        return None
    passed, failed, errors = (re.findall(rf"\b(\d+) {word}\b", lines[-1])
                              for word in ("passed", "failed", "errors?"))
    if not (passed or failed or errors):
        return None
    return (int(passed[-1]) if passed else 0,
            sum(int(found[-1]) for found in (failed, errors) if found))


def check_counts(output: str, command: str, executed: bool) -> tuple | None:
    """(passed, failed) of check.py. When it was executed, anything short of success is a failure."""
    self_passed = re.findall(r"^OK: self-test passed \((\d+)/\d+ mutations caught\)", output, re.M)
    failures = re.findall(r"^(\d+) problem\(s\)$|^self-test FAILED \((\d+)/", output, re.M)
    failed = sum(int(problems or missed) for problems, missed in failures)
    if executed and not failed:
        failed = len(re.findall(r"^(?:FAIL |self-test needs )", output, re.M))
        if "--self-test" in command and not self_passed:
            failed = max(1, failed)
    if not (failed or self_passed or re.search(r"^OK: all checks pass$", output, re.M)):
        return None
    return sum(map(int, self_passed)), failed


def counts(output: str, command: str, label: str) -> dict | None:
    """Passed and failed tests announced by summary lines; only these two integers are kept."""
    output = re.sub(r"\x1b\[[0-9;]*m", "", output)
    # both can be there, as in "check.py docs && npm test"
    found = [c for c in (runner_counts(output), check_counts(output, command, label == "check")) if c]
    if not found:
        return None
    return {"passed": sum(p for p, _ in found), "failed": sum(f for _, f in found)}


def fact(event: dict, project: Path, state: dict, redact) -> tuple | None:
    """(type, data) of the fact to journal, or None if the event is not worth one."""
    name, tool, agent_id = event["event"], event["tool"], event["agent_id"]
    if name in ("SubagentStart", "SubagentStop"):
        if not agent_id:
            return None
        kind = "agent_start" if name == "SubagentStart" else "agent_stop"
        return kind, {"agent_id": agent_id, "agent_type": event["agent_type"]}
    if name not in ("PostToolUse", "PostToolUseFailure"):
        return None
    command, file_path = event["command"], event["file_path"]
    if tool == "Bash" and isinstance(command, str):
        # from the raw command, before redaction; a background command has not finished yet
        label = "other" if event["background"] else tag(command, state.get("test_command"))
        if label == "other" and runs_room(command):
            return None  # the control room does not report on itself
        found = counts(event["output"], command, label) if label != "other" else None
        return "command", {
            "command": redact(command), "exit_code": event["exit_code"], "ok": event["ok"] and not (found and found["failed"]),
            "tag": label, "agent_id": agent_id,
            "counts": found,
        }
    if name == "PostToolUse" and tool in FILE_TOOLS and isinstance(file_path, str):
        root = project.resolve()
        target = (root / file_path).resolve()
        if root not in target.parents:
            return None
        return "file_write", {
            "path": target.relative_to(root).as_posix(), "tool": tool, "agent_id": agent_id,
        }
    return None


def record(raw: bytes) -> None:
    project = os.environ.get("CLAUDE_PROJECT_DIR")
    payload = None
    if not project:
        # without the env var, only the payload says where to look: parse it before the fast path
        payload = json.loads(raw)
        project = payload.get("cwd") or os.getcwd()
    # fast path: nothing else is loaded or parsed outside a Marcel project
    if not os.path.isfile(os.path.join(project, ".marcel", "state.json")):
        return
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import marcel_journal

    project = Path(project)
    state = marcel_journal.active_state(project)
    if not state:
        return
    entry = fact(fields(payload or json.loads(raw)), project, state, marcel_journal.redact)
    if entry:
        marcel_journal.append(project, "fact", *entry)


def main() -> None:
    try:
        record(sys.stdin.buffer.read())  # always drain stdin, even when there is nothing to do
    except Exception:
        pass  # a hook must never disturb the session
    sys.exit(0)


if __name__ == "__main__":
    main()
