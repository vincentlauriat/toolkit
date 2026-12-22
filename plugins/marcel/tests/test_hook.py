import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "runtime"
HOOK = RUNTIME / "marcel_hook.py"
sys.path.insert(0, str(RUNTIME))

import marcel_journal as mj  # noqa: E402

CHECK = "python3 -I /plugins/marcel/skills/marcel/scripts/check.py docs/specs"


class HookTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.p = Path(tmp.name)

    def start_run(self, **changes):
        mj.init_run(self.p, "fr", "new")
        if changes:
            mj.update_state(self.p, **changes)

    def hook(self, payload, env=None, cwd=None):
        """Run the hook as Claude Code does; it must always succeed silently."""
        raw = payload if isinstance(payload, str) else json.dumps(payload)
        done = subprocess.run(
            [sys.executable, str(HOOK)], input=raw.encode(), capture_output=True, timeout=10,
            env=env or {**os.environ, "CLAUDE_PROJECT_DIR": str(self.p)},
            cwd=str(cwd or self.p),
        )
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, b"", b""))

    def journal_bytes(self):
        return (self.p / ".marcel" / "journal.jsonl").read_bytes()

    def bash(self, command, stdout="", stderr="", interrupted=False, **extra):
        return {
            "hook_event_name": "PostToolUse", "cwd": str(self.p), "tool_name": "Bash",
            "tool_input": {"command": command},
            "tool_response": {"stdout": stdout, "stderr": stderr,
                              "interrupted": interrupted, "isImage": False},
            **extra,
        }

    def bash_failure(self, command, error):
        return {
            "hook_event_name": "PostToolUseFailure", "cwd": str(self.p), "tool_name": "Bash",
            "tool_input": {"command": command}, "error": error, "is_interrupt": False,
        }

    def last_fact(self):
        entry = mj.read(self.p)[-1]
        self.assertEqual(entry["kind"], "fact")
        return entry["type"], entry["data"]

    def test_inert_without_state(self):
        started = time.monotonic()
        self.hook(self.bash("true"))
        self.assertLess(time.monotonic() - started, 0.5)
        self.assertFalse((self.p / ".marcel").exists())

    def test_project_from_payload_cwd(self):
        self.start_run()
        env = {k: v for k, v in os.environ.items() if k != "CLAUDE_PROJECT_DIR"}
        with tempfile.TemporaryDirectory() as elsewhere:
            self.hook(self.bash("true"), env=env, cwd=elsewhere)
        self.assertEqual(self.last_fact()[1]["command"], "true")

    def test_inert_when_stopped(self):
        self.start_run(status="stopped_after_specs")
        before = self.journal_bytes()
        self.hook(self.bash("true"))
        self.assertEqual(self.journal_bytes(), before)

    def test_garbage_stdin(self):
        self.start_run()
        before = self.journal_bytes()
        inputs = [
            "", "not json", "{}", "[]", {"hook_event_name": "Unknown"},
            {"hook_event_name": "PostToolUse", "tool_name": "Bash"},
            {"hook_event_name": "PostToolUse", "tool_name": "Bash", "tool_input": "ls"},
            {"hook_event_name": "PostToolUse", "tool_name": "Write", "tool_input": {}},
            {"hook_event_name": "SubagentStart"},
        ]
        for raw in inputs:
            with self.subTest(raw=raw):
                self.hook(raw)
                self.assertEqual(self.journal_bytes(), before)

    def test_subagent_start_stop(self):
        self.start_run()
        for event in ("SubagentStart", "SubagentStop"):
            self.hook({"hook_event_name": event, "agent_id": "a1", "agent_type": "marcel:dev"})
        agent = {"agent_id": "a1", "agent_type": "marcel:dev"}
        self.assertEqual([(e["kind"], e["type"], e["data"]) for e in mj.read(self.p)],
                         [("fact", "agent_start", agent), ("fact", "agent_stop", agent)])

    def test_bash_check_pass(self):
        self.start_run()
        self.hook(self.bash(CHECK, stdout="OK: all checks pass\n", agent_id="a1"))
        self.assertEqual(self.last_fact(), ("command", {
            "command": CHECK, "exit_code": 0, "ok": True, "tag": "check",
            "agent_id": "a1", "counts": {"passed": 0, "failed": 0},
        }))

    def test_bash_failure(self):
        self.start_run()
        self.hook(self.bash_failure("false", "Exit code 1\nError: boom"))
        type_, data = self.last_fact()
        self.assertEqual(type_, "command")
        self.assertEqual((data["ok"], data["exit_code"], data["tag"]), (False, 1, "other"))
        self.assertIsNone(data["agent_id"])
        self.assertNotIn(b"boom", self.journal_bytes())

    def test_bash_interrupted(self):
        self.start_run()
        self.hook(self.bash("sleep 100", interrupted=True))
        data = self.last_fact()[1]
        self.assertEqual((data["ok"], data["exit_code"]), (False, None))

    def test_bash_redacted(self):
        self.start_run()
        self.hook(self.bash("export SUPABASE_KEY=abc && npm test", stdout="token abc"))
        self.assertIn("•••", self.last_fact()[1]["command"])
        self.assertNotIn(b"abc", self.journal_bytes())

    def test_test_tag_and_counts(self):
        self.start_run(test_command="npm test")
        cases = {
            "jest": ("Tests: 3 failed, 9 passed", (9, 3)),
            "jest with suites": ("Test Suites: 1 failed, 2 passed, 3 total\n"
                                 "Tests:       3 failed, 9 passed, 12 total\n"
                                 "Snapshots:   5 passed, 5 total", (9, 3)),
            "vitest colored": (" Test Files  1 failed (1)\n"
                               "      Tests  \x1b[31m3 failed\x1b[39m | \x1b[32m9 passed\x1b[39m", (9, 3)),
            "pytest": ("===== 9 passed in 0.12s =====", (9, 0)),
            "unittest ok": ("Ran 12 tests in 0.1s\n\nOK (skipped=1)", (11, 0)),
            "unittest single": ("Ran 1 test in 0.1s\n\nOK", (1, 0)),
            "unittest failed": ("Ran 12 tests in 0.1s\n\nFAILED (failures=3)", (9, 3)),
            "unittest errors": ("Ran 12 tests in 0.1s\n\nFAILED (failures=1, errors=2)", (9, 3)),
            "unittest subtests": ("Ran 11 tests in 1.0s\n\nFAILED (failures=31, errors=1)", (0, 32)),
            "unittest setup error": ("Ran 0 tests in 0.0s\n\nFAILED (errors=1)", (0, 1)),
            "pytest errors": ("==== 1 failed, 2 passed, 2 errors in 0.12s ====", (2, 3)),
            "pytest error only": ("1 error in 0.50s", (0, 1)),
            "errors outside the summary": ("handles 1 error\n3 passed in 0.1s", (3, 0)),
            "self-test": ("OK: self-test passed (14/14 mutations caught)", (14, 0)),
            "silent": ("done", None),
            "no summary line": ("retried: 2 passed through proxy", None),
            "prose starting with Tests": ("Tests of the proxy: 2 passed", None),
            "unittest unexpected success": ("Ran 3 tests in 0.1s\n\nFAILED (unexpected successes=1)", (2, 1)),
            "bare FAILED": ("Ran 3 tests in 0.1s\n\nFAILED", (2, 1)),
        }
        for name, (output, expected) in cases.items():
            with self.subTest(name):
                self.hook(self.bash("cd app && npm test", stderr=output))
                data = self.last_fact()[1]
                self.assertEqual(data["tag"], "test")
                counts = expected and {"passed": expected[0], "failed": expected[1]}
                self.assertEqual(data["counts"], counts)
        with self.subTest("failure event"):
            self.hook(self.bash_failure("npm test", "Exit code 1\nTests: 3 failed, 9 passed"))
            data = self.last_fact()[1]
            self.assertEqual((data["tag"], data["counts"]), ("test", {"passed": 9, "failed": 3}))
        with self.subTest("untagged commands keep no counts"):
            self.hook(self.bash("ls", stdout="9 passed"))
            self.assertEqual((self.last_fact()[1]["tag"], self.last_fact()[1]["counts"]),
                             ("other", None))
        for unset in (None, ""):
            with self.subTest(test_command=unset):
                mj.update_state(self.p, test_command=unset)
                self.hook(self.bash("ls"))
                self.assertEqual(self.last_fact()[1]["tag"], "other")

    def test_check_tag_needs_an_execution(self):
        self.start_run()
        executed = [
            "cat <<EOF > notes\nhello\nEOF\npython3 check.py docs", "python3 check.py d <<EOF\ny\nEOF",
            CHECK, "python scripts/check.py", "cd docs && /usr/bin/python3.12 -I ../check.py .",
            'python3 -I "/My Plugins/scripts/check.py" docs/specs', "LANG=C python3 -W error check.py",
        ]
        read = [
            "cat check.py", "grep -n python check.py", "grep python3 skills/check.py",
            "echo python3 check.py", "python3 -m py_compile check.py", "python3 other.py check.py",
            "python3 my-check.py",
            "cat <<EOF\npython3 check.py\nEOF", "cat > ci.sh <<-'END'\n\tpython3 check.py\n\tEND",
            "cat <<EOF\npython3 check.py",
        ]
        for tag, commands in (("check", executed), ("other", read)):
            for command in commands:
                with self.subTest(command=command):
                    self.hook(self.bash(command))
                    self.assertEqual(self.last_fact()[1]["tag"], tag)

    def test_failed_counts_are_not_ok(self):
        self.start_run(test_command="npm test")
        self.hook(self.bash("npm test | tail -5", stdout="Tests: 2 failed, 5 passed"))
        data = self.last_fact()[1]
        self.assertEqual((data["tag"], data["ok"], data["exit_code"]), ("test", False, 0))
        self.hook(self.bash("npm test | tail -5", stdout="Tests: 5 passed"))
        self.assertIs(self.last_fact()[1]["ok"], True)

    def test_check_output_decides_ok(self):
        self.start_run()
        piped, self_test = CHECK + " | tail -3", CHECK + " --self-test | tail -3"
        cases = [
            (piped, "FAIL a\nFAIL b\n2 problem(s)", (0, 2)),
            (piped, "FAIL 01-prd.md: placeholder", (0, 1)),
            (piped, "OK: all checks pass", (0, 0)),
            (self_test, "OK: self-test passed (5/5 mutations caught)", (5, 0)),
            (self_test, "self-test FAILED (2/5 mutations not caught)", (0, 2)),
            (self_test, "FAIL checker catches: empty file\nOK   checker catches: x", (0, 1)),
            (self_test, "self-test needs a passing baseline; fix the documents first", (0, 1)),
            (self_test, "", (0, 1)),
        ]
        for command, output, (passed, failed) in cases:
            with self.subTest(output=output):
                self.hook(self.bash(command, stdout=output))
                data = self.last_fact()[1]
                self.assertEqual((data["counts"], data["ok"]),
                                 ({"passed": passed, "failed": failed}, not failed))

    def test_background_command_is_not_a_proof(self):
        self.start_run(test_command="npm test")
        for command in ("npm test", CHECK):
            with self.subTest(command=command):
                payload = self.bash(command)
                payload["tool_input"]["run_in_background"] = True
                self.hook(payload)
                data = self.last_fact()[1]
                self.assertEqual((data["tag"], data["counts"]), ("other", None))

    def test_file_write_inside_only(self):
        self.start_run()

        def write(tool, path, **extra):
            self.hook({"hook_event_name": "PostToolUse", "cwd": str(self.p), "tool_name": tool,
                       "tool_input": {"file_path": str(path), "content": "x" * 200_000},
                       "tool_response": {}, **extra})

        write("Write", self.p / "docs" / "specs" / "01-prd.md")
        self.assertEqual(self.last_fact(), ("file_write", {
            "path": "docs/specs/01-prd.md", "tool": "Write", "agent_id": None}))
        before = self.journal_bytes()
        write("Write", "/tmp/x")
        write("Edit", self.p / ".." / "outside.md")
        self.assertEqual(self.journal_bytes(), before)
        write("MultiEdit", self.p / "a.py", agent_id="a1")
        self.assertEqual(self.last_fact(), ("file_write", {
            "path": "a.py", "tool": "MultiEdit", "agent_id": "a1"}))

    def test_control_room_commands_are_not_journaled(self):
        self.start_run()
        room = '"/plug ins/marcel/skills/marcel"/../../runtime/'
        for command in (
            f"python3 {room}marcel_journal.py narrate coach --project /p --data '{{\"text\":\"a\"}}'",
            f"python3 {room}marcel_server.py start --project /p --open",
            'python3 "/plug ins/runtime/marcel_journal.py" status --project /p',
            "cd /p && /usr/bin/python3 runtime/marcel_server.py stop --project .",
        ):
            with self.subTest(command=command):
                self.hook(self.bash(command))
                self.hook(self.bash_failure(command, "Exit code 2\nboom"))
                self.assertEqual(mj.read(self.p), [])

    def test_control_room_filter_keeps_other_commands(self):
        self.start_run(test_command="npm test")
        for command, label in (
            ("cat runtime/marcel_journal.py", "other"),
            ("python3 -m pytest tests/test_marcel_journal.py", "other"),
            ("python3 runtime/my_marcel_server.py", "other"),
            (CHECK, "check"),
            (f"python3 runtime/marcel_journal.py status --project . && {CHECK}", "check"),
            ("python3 runtime/marcel_server.py status --project . ; npm test", "test"),
        ):
            with self.subTest(command=command):
                before = len(mj.read(self.p))
                self.hook(self.bash(command))
                self.assertEqual(len(mj.read(self.p)), before + 1)
                self.assertEqual(self.last_fact()[1]["tag"], label)

    def test_hooks_json_valid(self):
        hooks = json.loads((ROOT / "hooks" / "hooks.json").read_text())["hooks"]
        self.assertEqual(set(hooks), {"SubagentStart", "SubagentStop",
                                      "PostToolUse", "PostToolUseFailure"})
        for event, groups in hooks.items():
            for group in groups:
                for entry in group["hooks"]:
                    with self.subTest(event=event):
                        self.assertEqual(entry["type"], "command")
                        self.assertEqual(entry["timeout"], 5)
                        self.assertIn("${CLAUDE_PLUGIN_ROOT}", entry["command"])
                        self.assertIn("/runtime/marcel_hook.py", entry["command"])
        self.assertEqual([g["matcher"] for g in hooks["PostToolUse"]], ["Bash|Write|Edit|MultiEdit"])
        self.assertEqual([g["matcher"] for g in hooks["PostToolUseFailure"]], ["Bash"])


if __name__ == "__main__":
    unittest.main()
