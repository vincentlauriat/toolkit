import re
import shlex
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL_DIR = ROOT / "skills" / "marcel"
SKILL = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
sys.path.insert(0, str(ROOT / "runtime"))

import marcel_journal  # noqa: E402
import marcel_server  # noqa: E402

PARSERS = {"marcel_journal.py": marcel_journal.build_parser, "marcel_server.py": marcel_server.build_parser}
# the data keys of each narration (room/model.js; `reason` is only journaled)
DATA_KEYS = {
    "round": {"n", "title", "summary"}, "coach": {"text"}, "decision": {"question"},
    "doc": {"file", "title"}, "stop": {"reason"},
}


SKILL_VAR = "${CLAUDE_SKILL_DIR}"  # substituted by Claude Code in the body and in allowed-tools alike


def allowed_tools():
    """The allowed-tools rules of the frontmatter, a YAML list of single-quoted strings."""
    front = SKILL.split("---\n")[1]
    block = re.search(r"(?m)^allowed-tools:\n((?:  - .*\n)+)", front)
    assert block, "allowed-tools must be a YAML list"
    return [re.fullmatch(r"  - '(.*)'", line)[1] for line in block[1].splitlines()]


def rule_matches(rule: str, command: str) -> bool:
    """Bash(...) rule semantics of Claude Code: `*` matches any text; a trailing ` *` also the bare command."""
    pattern = re.fullmatch(r"Bash\((.*)\)", rule)[1]
    regex = re.escape(pattern).replace(r"\*", ".*")
    if pattern.endswith(" *"):
        regex = regex[: -len(r"\ .*")] + r"(?: .*)?"
    return re.fullmatch(regex, command, re.S) is not None


def prescribed_commands():
    """Every command line SKILL.md has Claude run with the skill's scripts, as written."""
    blocks = re.findall(r"^```bash\n(.*?)^```", SKILL, re.M | re.S)
    lines = [line for line in "".join(blocks).splitlines() if SKILL_VAR in line]
    inline = re.findall(r"`(python3 [^`]*" + re.escape(SKILL_VAR) + r"[^`]*)`", SKILL)
    return lines + inline


def control_room_commands():
    """(script, argv) of every runtime command of the Control room code blocks, placeholders filled."""
    section = SKILL.split("\n## Control room\n")[1].split("\n## ")[0]
    blocks = re.findall(r"^```bash\n(.*?)^```", section, re.M | re.S)
    commands = []
    for line in "".join(blocks).splitlines():
        line = line.replace(SKILL_VAR, str(SKILL_DIR)).replace("<project>", "/tmp/a project")
        python, path, *argv = shlex.split(line)
        assert python == "python3", line
        commands.append((Path(path).name, argv))
    return commands


class SkillWiringTest(unittest.TestCase):
    def test_control_room_section(self):
        self.assertRegex(SKILL, r"(?m)^## Control room$")

    def test_mentions_the_calls(self):
        for needle in ("marcel_journal.py init", "marcel_server.py start", "narrate round",
                       "narrate doc", "chapter 2", "stopped_after_specs"):
            with self.subTest(needle=needle):
                self.assertIn(needle, SKILL)

    def test_runtime_paths_exist(self):
        paths = set(re.findall(r"(?:\.\./)*runtime/\w+\.py", SKILL))
        self.assertEqual(len(paths), 2, paths)
        for path in paths:
            with self.subTest(path=path):
                self.assertTrue((SKILL_DIR / path).is_file(), path)

    def test_commands_parse_with_the_real_parsers(self):
        narrated = set()
        for script, argv in control_room_commands():
            with self.subTest(script=script, argv=argv):
                args = PARSERS[script]().parse_args(argv)  # exits on an unknown flag or command
                if args.command == "narrate":
                    narrated.add(args.type)
                    self.assertIsInstance(args.data, dict)
                    self.assertEqual(set(args.data), DATA_KEYS[args.type])
        self.assertEqual(narrated, set(DATA_KEYS))

    def test_start_always_refreshes_the_settings(self):
        first = [argv for _, argv in control_room_commands()[:4]]
        self.assertEqual([argv[0] for argv in first], ["init", "set", "chapter", "start"])
        self.assertEqual({a.partition("=")[0] for a in first[1] if "=" in a}, {"lang", "mode", "specs_dir"})

    def test_allowed_tools_cover_every_prescribed_command(self):
        rules, commands = allowed_tools(), prescribed_commands()
        self.assertGreaterEqual(len(commands), 15)
        self.assertNotIn("<skill-dir>", SKILL)
        for command in commands:
            with self.subTest(command=command):
                self.assertTrue(any(rule_matches(rule, command) for rule in rules))
        for needle in ("set status=stopped_early", "--self-test", "marcel_server.py stop"):
            self.assertTrue(any(needle in command for command in commands), needle)

    def test_allowed_tools_stay_narrow(self):
        rules = allowed_tools()
        self.assertEqual(rules, [
            f'Bash(python3 "{SKILL_VAR}"/../../runtime/marcel_journal.py *)',
            f'Bash(python3 "{SKILL_VAR}"/../../runtime/marcel_server.py *)',
            f'Bash(python3 -I "{SKILL_VAR}"/check.py *)',
        ])
        for rule in rules:
            self.assertEqual(rule.count("*"), 1, rule)  # only the trailing wildcard
            self.assertTrue(rule.endswith(" *)"), rule)
        for command in ("python3 -c 'import os'", "python3 /tmp/marcel_journal.py init",
                        f'python3 "{SKILL_VAR}"/../../runtime/other.py x', "rm -rf /",
                        f'python3 "{SKILL_VAR}"/check.py docs', f'python3 -I "{SKILL_VAR}"/check.pyx'):
            with self.subTest(command=command):
                self.assertFalse(any(rule_matches(rule, command) for rule in rules))

    def test_no_framework_name(self):
        self.assertNotIn("bmad", SKILL.lower())


if __name__ == "__main__":
    unittest.main()
