import re
import unittest
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parents[1] / "skills" / "marcel"
SKILL = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")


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

    def test_no_framework_name(self):
        self.assertNotIn("bmad", SKILL.lower())


if __name__ == "__main__":
    unittest.main()
