import unittest

from app.db import connect, reset_dataset, snapshot_cases


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.conn = connect(":memory:")

    def tearDown(self):
        self.conn.close()

    def test_reset_restores_five_cases(self):
        reset_dataset(self.conn)
        self.assertEqual(self.conn.execute("SELECT count(*) FROM cases").fetchone()[0], 5)

    def test_reset_restores_five_notes(self):
        reset_dataset(self.conn)
        self.assertEqual(self.conn.execute("SELECT count(*) FROM notes").fetchone()[0], 5)

    def test_seed_case_values(self):
        reset_dataset(self.conn)
        cases = snapshot_cases(self.conn)
        self.assertEqual([c["name"] for c in cases], ["Альфа", "Бета", "Гамма", "Дельта", "Эпсилон"])
        self.assertEqual(cases[0]["hearing_at"], "15.01.2027 10:00")
        self.assertIsNone(cases[1]["next_step"])

    def test_snapshot_is_ordered_by_id(self):
        reset_dataset(self.conn)
        self.assertEqual([c["id"] for c in snapshot_cases(self.conn)], [1, 2, 3, 4, 5])

    def test_repeated_reset_is_identical(self):
        reset_dataset(self.conn)
        first = snapshot_cases(self.conn)
        reset_dataset(self.conn)
        self.assertEqual(snapshot_cases(self.conn), first)

    def test_reset_restores_model_call_limit(self):
        reset_dataset(self.conn)
        self.conn.execute("UPDATE settings SET value='2' WHERE key='model_calls_limit'")
        reset_dataset(self.conn)
        self.assertEqual(self.conn.execute("SELECT value FROM settings WHERE key='model_calls_limit'").fetchone()[0], "10")


if __name__ == "__main__":
    unittest.main()
