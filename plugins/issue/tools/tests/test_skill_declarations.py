"""The repair skill declares its own review standing: run as a `method:` skill it sits outside the
outer review loop, because the Fix → Review pass each batch runs is its review. What is pinned is
the declaration's presence in both languages, by its handles -- the marker, the `method:` wording,
the outer-review word, and the loop it names -- never a whole sentence.

How to run (either works):

    python -m unittest discover -s plugins/issue/tools/tests -t plugins/issue/tools
    python plugins/issue/tools/tests/test_skill_declarations.py
"""

from __future__ import annotations

import unittest
from pathlib import Path

SKILLS = Path(__file__).resolve().parents[2] / 'skills'


class TestTheRepairSkillDeclaresItsOwnReview(unittest.TestCase):

    def test_both_languages_declare_the_outer_review_skip(self):
        for lang, marker, outer in (('en', 'Review self-declaration', 'outer review'),
                                    ('zh', '复审自声明', '外层复审')):
            with self.subTest(lang=lang):
                text = (SKILLS / lang / 'sw-issue-repair' / 'SKILL.md').read_text(encoding='utf-8')
                self.assertIn(marker, text, 'the skill does not declare its review standing')
                self.assertIn('`method:`', text)
                self.assertIn(outer, text)
                self.assertIn('Fix → Review', text)


if __name__ == '__main__':
    unittest.main(verbosity=2)
