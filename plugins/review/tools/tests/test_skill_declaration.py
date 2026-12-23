"""The review skill declares its own standing: it is the line's acceptance review itself, so a
`method:` run sits under no outer review loop. What is pinned is the declaration's presence in both
languages, by its handles -- the marker, the `method:` wording, the outer-review word -- never a
whole sentence.

How to run (either works):

    python -m unittest discover -s plugins/review/tools/tests -t plugins/review/tools
    python plugins/review/tools/tests/test_skill_declaration.py
"""

from __future__ import annotations

import unittest
from pathlib import Path

SKILLS = Path(__file__).resolve().parents[2] / 'skills'


class TestTheReviewSkillDeclaresItself(unittest.TestCase):

    def test_both_languages_declare_the_outer_review_skip(self):
        for lang, marker, outer in (('en', 'Review self-declaration', 'outer review'),
                                    ('zh', '复审自声明', '外层复审')):
            with self.subTest(lang=lang):
                text = (SKILLS / lang / 'sw-review' / 'SKILL.md').read_text(encoding='utf-8')
                self.assertIn(marker, text, 'the skill does not declare its review standing')
                self.assertIn('`method:`', text)
                self.assertIn(outer, text)


if __name__ == '__main__':
    unittest.main(verbosity=2)
