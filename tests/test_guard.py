import unittest

from app.db import connect, reset_dataset, snapshot_cases
from app.guard import validate_apply, validate_plan
from app.rules import expected_changes, requires_attention


def make_plan(cases):
    return {
        "summary": "Поднять приоритет дел, требующих внимания.",
        "decisions": [
            {"case_id": case["id"], "reasons": ["Требует внимания по правилу."], "changes": expected_changes(case)}
            for case in cases if requires_attention(case)
        ],
        "untouched": [
            {"case_id": case["id"], "reason": "Не требует внимания по правилу."}
            for case in cases if not requires_attention(case)
        ],
        "remarks": [],
    }


class GuardTests(unittest.TestCase):
    def setUp(self):
        self.conn = connect(":memory:")
        reset_dataset(self.conn)
        self.snapshot = snapshot_cases(self.conn)
        self.valid = make_plan(self.snapshot)

    def tearDown(self):
        self.conn.close()

    def test_valid_plan_accepted(self):
        self.assertEqual(validate_plan(self.valid, self.snapshot), [])

    def test_closed_case_in_decisions_rejected(self):
        self.valid["decisions"].append({"case_id": 4, "reasons": ["x"], "changes": []})
        self.assertTrue(validate_plan(self.valid, self.snapshot))

    def test_status_change_rejected(self):
        self.valid["decisions"][0]["changes"][0]["field"] = "status"
        self.assertTrue(validate_plan(self.valid, self.snapshot))

    def test_wrong_to_rejected(self):
        self.valid["decisions"][0]["changes"][0]["to"] = "Обычный"
        self.assertTrue(validate_plan(self.valid, self.snapshot))

    def test_wrong_from_rejected(self):
        self.valid["decisions"][0]["changes"][0]["from"] = "Высокий"
        self.assertTrue(validate_plan(self.valid, self.snapshot))

    def test_missing_decision_rejected(self):
        self.valid["decisions"].pop()
        self.assertTrue(validate_plan(self.valid, self.snapshot))

    def test_unknown_extra_case_rejected(self):
        self.valid["decisions"].append({"case_id": 99, "reasons": ["x"], "changes": []})
        self.assertTrue(validate_plan(self.valid, self.snapshot))

    def test_empty_reason_rejected(self):
        self.valid["decisions"][0]["reasons"] = ["   "]
        self.assertTrue(validate_plan(self.valid, self.snapshot))

    def test_extra_change_key_rejected(self):
        self.valid["decisions"][0]["changes"][0]["status"] = "Закрыта"
        self.assertTrue(validate_plan(self.valid, self.snapshot))

    def test_empty_untouched_reason_rejected(self):
        self.valid["untouched"][0]["reason"] = ""
        self.assertTrue(validate_plan(self.valid, self.snapshot))

    def test_uncovered_untouched_case_rejected(self):
        self.valid["untouched"].pop()
        self.assertTrue(validate_plan(self.valid, self.snapshot))

    def test_apply_accepts_confirmable_plan(self):
        row = {"status": "ожидает подтверждения", "sandbox_ok": 1, "payload": self.valid, "snapshot": self.snapshot}
        self.assertEqual(validate_apply(row, self.snapshot, self.snapshot), [])

    def test_apply_rejects_stale_snapshot(self):
        current = [dict(x) for x in self.snapshot]
        current[0]["client"] = "изменено"
        row = {"status": "ожидает подтверждения", "sandbox_ok": 1, "payload": self.valid, "snapshot": self.snapshot}
        self.assertTrue(validate_apply(row, self.snapshot, current))


if __name__ == "__main__":
    unittest.main()
