import re
import unittest
from pathlib import Path
from app import tools


class Stage4Tests(unittest.TestCase):
    def test_prompts_match_brief(self):
        brief = (Path(__file__).resolve().parents[1] / 'docs' / 'бриф-ДЗ-lite-12.md').read_text(encoding='utf-8')
        section = brief.split('### 3.5.', 1)[1]
        canonical = section.split('```', 2)[1].strip()
        normalize = lambda s: re.sub(r' {2,}', ' ', s.replace('\r\n', '\n').strip())
        self.assertEqual(normalize(tools.SYSTEM_PROMPT), normalize(canonical))
        self.assertIn('Оформление плана для человека', tools.SYSTEM_PROMPT)
        self.assertIn('поле client', tools.SYSTEM_PROMPT)
        self.assertIn('hearing_at — «дата заседания»', tools.SYSTEM_PROMPT)
        self.assertIn('Правило отбора', tools.SYSTEM_PROMPT)
        task = brief.split('### 3.4.', 1)[1].split('\n> ', 1)[1].split('\n', 1)[0]
        self.assertEqual(tools.PROMPT_TEXT, task)
