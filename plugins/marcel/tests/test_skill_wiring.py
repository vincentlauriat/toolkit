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


def control_room_commands():
    """(script, argv) of every runtime command of the Control room code blocks, placeholders filled."""
    section = SKILL.split("\n## Control room\n")[1].split("\n## ")[0]
    blocks = re.findall(r"^```bash\n(.*?)^```", section, re.M | re.S)
    commands = []
    for line in "".join(blocks).splitlines():
        line = line.replace("<skill-dir>", str(SKILL_DIR)).replace("<project>", "/tmp/a project")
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

    def test_no_framework_name(self):
        self.assertNotIn("bmad", SKILL.lower())


if __name__ == "__main__":
    unittest.main()
