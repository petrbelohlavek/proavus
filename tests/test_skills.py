"""Skills work in Claude Code and in Codex (ADR 0070)."""

from __future__ import annotations

import unittest

import yaml

from helpers import ROOT

SKILLS = sorted((ROOT / "skills").glob("*/SKILL.md"))


class Skills(unittest.TestCase):
    def test_only_the_user_starts_the_same_skills_in_both(self):
        self.assertTrue(SKILLS)
        for skill in SKILLS:
            header = yaml.safe_load(skill.read_text(encoding="utf-8").split("---\n")[1])
            policy = skill.parent / "agents" / "openai.yaml"
            codex = yaml.safe_load(policy.read_text(encoding="utf-8"))["policy"] if policy.is_file() else {}
            self.assertEqual(header.get("disable-model-invocation", False),
                             not codex.get("allow_implicit_invocation", True), skill.parent.name)

    def test_plugin_folder_is_explained_before_it_is_used(self):
        for skill in SKILLS:
            text = skill.read_text(encoding="utf-8")
            note = text.find("**Codex and other agents:**")
            self.assertGreater(note, 0, skill.parent.name)
            self.assertLess(note, text.find("${CLAUDE_PLUGIN_ROOT}"), skill.parent.name)


if __name__ == "__main__":
    unittest.main()
