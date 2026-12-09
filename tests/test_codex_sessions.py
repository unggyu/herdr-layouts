import importlib.util
from pathlib import Path
import tempfile
import unittest

module = Path(__file__).resolve().parents[1] / "payload/mods/menu-files/codex_sessions.py"
spec = importlib.util.spec_from_file_location("codex_sessions", module)
sessions = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sessions)

FIRST = "00000000-0000-4000-8000-000000000001"
SECOND = "00000000-0000-4000-8000-000000000002"


class CodexSessionsTest(unittest.TestCase):
    def test_history_is_unique_recent_and_scoped_to_terminal_instance(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "history.sqlite"
            for session_id in (FIRST, SECOND, FIRST):
                sessions.record(db, "t1", 10, session_id)
            sessions.record(db, "t2", 10, SECOND)
            self.assertEqual([r["id"] for r in sessions.history(db, None, "t1", 10)], [FIRST, SECOND])
            self.assertEqual([r["id"] for r in sessions.history(db, None, "t2", 10)], [SECOND])
            self.assertEqual(sessions.history(db, None, "t1", 11), [])

    def test_legacy_history_follows_restored_pane_with_replaced_terminal(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "history.sqlite"
            sessions.record(db, "t1", 10, FIRST)
            sessions.bind_pane(db, "p1", "t1", 10)
            sessions.record(db, "t2", 11, SECOND, title="세션 제목")
            sessions.bind_pane(db, "p1", "t2", 11)
            sessions.save_titles(db, {FIRST: "이전 제목"})

            self.assertEqual(sessions.history(db, "p1", "t3", 12), [
                {"id": SECOND, "title": "세션 제목"},
                {"id": FIRST, "title": "이전 제목"},
            ])
            self.assertEqual(sessions.history(db, "p2", "t1", 99), [])

    def test_record_rejects_text_that_is_not_a_session_id(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "history.sqlite"
            with self.assertRaises(ValueError):
                sessions.record(db, "t1", 10, FIRST + "\n")
            self.assertEqual([r["id"] for r in sessions.history(db, None, "t1", 10)], [])


if __name__ == "__main__":
    unittest.main()
