import json
import unittest
from pathlib import Path

from app.db import reset_dataset, snapshot_cases
from app.rules import EXPECTED_ATTENTION_NAMES, expected_changes, pick_attention
from app.db import connect


class RulesTests(unittest.TestCase):
    def setUp(self):
        self.conn = connect(":memory:")
        reset_dataset(self.conn)
        self.cases = snapshot_cases(self.conn)

    def tearDown(self):
        self.conn.close()

    def test_seed_attention_names(self):
        self.assertEqual([x["name"] for x in pick_attention(self.cases)], EXPECTED_ATTENTION_NAMES)

    def test_alpha_priority_only(self):
        self.assertEqual(expected_changes(self.cases[0]), [{"field": "priority", "from": "Обычный", "to": "Высокий"}])

    def test_beta_priority_and_next_step(self):
        self.assertEqual([x["field"] for x in expected_changes(self.cases[1])], ["priority", "next_step"])

    def test_epsilon_priority_and_next_step(self):
        self.assertEqual([x["field"] for x in expected_changes(self.cases[4])], ["priority", "next_step"])

    def test_gamma_unchanged(self):
        self.assertEqual(expected_changes(self.cases[2]), [])

    def test_delta_unchanged_when_closed(self):
        self.assertEqual(expected_changes(self.cases[3]), [])

    def test_seed_has_five_expected_operations(self):
        self.assertEqual(sum(len(expected_changes(c)) for c in self.cases), 5)


if __name__ == "__main__":
    unittest.main()
