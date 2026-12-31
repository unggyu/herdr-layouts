import importlib.util
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

module = Path(__file__).resolve().parents[1] / "payload/mods/menu-files/codex_sessions.py"
spec = importlib.util.spec_from_file_location("codex_sessions", module)
sessions = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sessions)

FIRST = "00000000-0000-4000-8000-000000000001"
SECOND = "00000000-0000-4000-8000-000000000002"


def record_codex(db, terminal, created, session_id, title=None):
    titles = {("codex", session_id): title} if title else {}
    sessions.persist_scan(db, {}, [(terminal, created, "codex", session_id)], titles)


class CodexSessionsTest(unittest.TestCase):
    def test_paste_uses_layout_targets_despite_stale_core_tab_labels(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "history.sqlite"
            record_codex(db, "t1", 10, FIRST)
            record_codex(db, "t2", 20, SECOND)
            terms = {
                "t1": {"created_ms": 10, "state": "live", "labels": {"herdr.tab": "tab1"}},
                "t2": {"created_ms": 20, "state": "live", "labels": {"herdr.tab": "old-tab"}},
            }
            targets = [{"terminal": "t1", "pane": "p1"}, {"terminal": "t2", "pane": "p2"}]
            bridge = SimpleNamespace(Conn=Mock(), type_into=Mock())
            with patch.object(sessions, "DB", db), patch.dict(sys.modules, {"terminal_input": bridge}), \
                    patch.object(sessions, "get_terminal", side_effect=terms.__getitem__), \
                    patch.object(sessions, "collect") as scan:
                self.assertEqual(sessions.paste(targets), {"pasted": 2, "skipped": 0, "errors": {}})
                scan.assert_not_called()
            pasted = {call.args[1]: call.args[2][0]["text"] for call in bridge.type_into.call_args_list}
            self.assertEqual(pasted, {"t1": FIRST, "t2": SECOND})

    def test_tab_paste_collects_missing_panes_together_and_uses_their_own_ids(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "history.sqlite"
            targets = [{"terminal": "t1", "pane": "p1"}, {"terminal": "t2", "pane": "p2"}]
            terminal = {"created_ms": 10, "state": "live", "foreground": {"name": "wsl.exe"},
                        "labels": {"herdr.tab": "tab1"}}
            bridge = SimpleNamespace(Conn=Mock(), type_into=Mock())

            def collect(panes, *, targets):
                self.assertEqual(panes, {"t1": "p1", "t2": "p2"})
                self.assertEqual(targets, ["t1", "t2"])
                record_codex(db, "t1", 10, FIRST)
                record_codex(db, "t2", 10, SECOND)

            with patch.object(sessions, "DB", db), patch.dict(sys.modules, {"terminal_input": bridge}), \
                    patch.object(sessions, "get_terminal", return_value=terminal), \
                    patch.object(sessions, "collect", side_effect=collect) as scan:
                self.assertEqual(sessions.paste(targets), {"pasted": 2, "skipped": 0, "errors": {}})
                scan.assert_called_once()
            pasted = {call.args[1]: call.args[2][0]["text"] for call in bridge.type_into.call_args_list}
            self.assertEqual(pasted, {"t1": FIRST, "t2": SECOND})

    def test_a_failed_screen_read_preserves_terminal_metadata_for_the_scan(self):
        terminal = {"created_ms": 10, "pid": 42, "state": "live",
                    "labels": {"herdr.tab": "tab1"}, "title": "Codex | project",
                    "foreground": {"name": "wsl.exe"}}
        with patch.object(sessions, "get_terminal", return_value=terminal), \
                patch.object(sessions, "output", side_effect=TimeoutError):
            self.assertEqual(sessions.inspect_terminal("t1"), {
                "address": "t1", "pid": 42, "created": 10, "title": "Codex | project", "screen_text": "",
            })

    def test_list_recovers_missing_history_for_the_requested_pane(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "history.sqlite"
            terminal = {"created_ms": 10, "state": "live", "foreground": {"name": "wsl.exe"}}

            def collect(panes, *, targets):
                self.assertEqual(panes, {"t1": "p1"})
                self.assertEqual(targets, ["t1"])
                record_codex(db, "t1", 10, FIRST, "복구된 세션")

            with patch.object(sessions, "DB", db), patch.object(sessions, "get_terminal", return_value=terminal), \
                    patch.object(sessions, "collect", side_effect=collect) as scan:
                expected = {"sessions": [{"provider": "codex", "id": FIRST, "title": "복구된 세션"}], "created": "10"}
                self.assertEqual(sessions.list_sessions("t1", "p1"), expected)
                self.assertEqual(sessions.list_sessions("t1", "p1"), expected)
                self.assertEqual(scan.call_count, 1 if sessions.os.name == "nt" else 2)

    def test_resume_submits_one_command_per_idle_shell(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "history.sqlite"
            record_codex(db, "t1", 10, FIRST)
            record_codex(db, "t2", 20, SECOND)
            record_codex(db, "t3", 30, FIRST)
            targets = [{"terminal": f"t{i}", "pane": f"p{i}"} for i in range(1, 4)]
            terms = {f"t{i}": {"created_ms": i * 10, "state": "live"} for i in range(1, 4)}
            bridge = SimpleNamespace(Conn=Mock(), type_into=Mock())
            with patch.object(sessions, "DB", db), patch.dict(sys.modules, {"terminal_input": bridge}), \
                    patch.object(sessions, "get_terminal", side_effect=terms.__getitem__), \
                    patch.object(sessions, "collect"), \
                    patch.object(sessions, "empty_shell", side_effect=lambda address, _: address != "t3"):
                result = sessions.paste(targets, resume=True)
            self.assertEqual(result, {"pasted": 2, "skipped": 1, "errors": {}})
            commands = {call.args[1]: call.args[2] for call in bridge.type_into.call_args_list}
            self.assertEqual(commands, {
                "t1": [{"text": f"\x1b[200~codex resume {FIRST}\x1b[201~"}, {"key": "enter", "mods": 0}],
                "t2": [{"text": f"\x1b[200~codex resume {SECOND}\x1b[201~"}, {"key": "enter", "mods": 0}],
            })

    def test_resume_requires_a_blank_shell_prompt(self):
        term = {"foreground": {"name": "bash"}}
        with patch.object(sessions.os, "name", "posix"), \
                patch.object(sessions, "output", side_effect=[b"ung@host:~/folder$ ", b"ung@host:~/folder$ echo draft"]):
            self.assertTrue(sessions.empty_shell("t1", term))
            self.assertFalse(sessions.empty_shell("t1", term))
        with patch.object(sessions.os, "name", "posix"), patch.object(sessions, "output") as output:
            self.assertFalse(sessions.empty_shell("t1", {"foreground": {"name": "codex"}}))
            output.assert_not_called()

    def test_resume_accepts_repainted_prompt_without_a_draft(self):
        term = {"foreground": {"name": "bash"}}
        prompt = b"ung@host:~/project with spaces$ "
        with patch.object(sessions.os, "name", "posix"), \
                patch.object(sessions, "output", side_effect=[
                    prompt * 2,
                    prompt * 2 + b"echo draft",
                    prompt + b"user@other:~/folder$ ",
                ]):
            self.assertTrue(sessions.empty_shell("t1", term))
            self.assertFalse(sessions.empty_shell("t1", term))
            self.assertFalse(sessions.empty_shell("t1", term))

    def test_tab_lists_saved_ids_under_their_own_panes(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "history.sqlite"
            record_codex(db, "t1", 10, FIRST, "First")
            record_codex(db, "t2", 20, SECOND, "Second")
            terms = {
                "t1": {"created_ms": 10, "state": "live"},
                "t2": {"created_ms": 20, "state": "live"},
            }
            with patch.object(sessions, "DB", db), \
                    patch.object(sessions, "get_terminal", side_effect=terms.__getitem__):
                rows = sessions.tab_sessions([{"terminal": "t1", "pane": "p1"},
                                              {"terminal": "t2", "pane": "p2"}])["panes"]
            self.assertEqual([(row["pane"], row["sessions"][0]["id"]) for row in rows],
                             [("p1", FIRST), ("p2", SECOND)])

    def test_history_is_unique_recent_and_scoped_to_terminal_instance(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "history.sqlite"
            for session_id in (FIRST, SECOND, FIRST):
                record_codex(db, "t1", 10, session_id)
            record_codex(db, "t2", 10, SECOND)
            self.assertEqual([r["id"] for r in sessions.history(db, None, "t1", 10)], [FIRST, SECOND])
            self.assertEqual([r["id"] for r in sessions.history(db, None, "t2", 10)], [SECOND])
            self.assertEqual(sessions.history(db, None, "t1", 11), [])

    def test_legacy_history_follows_restored_pane_with_replaced_terminal(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "history.sqlite"
            record_codex(db, "t1", 10, FIRST)
            sessions.bind_pane(db, "p1", "t1", 10)
            record_codex(db, "t2", 11, SECOND, title="세션 제목")
            sessions.bind_pane(db, "p1", "t2", 11)
            sessions.persist_scan(db, {}, [], {("codex", FIRST): "이전 제목"})

            self.assertEqual(sessions.history(db, "p1", "t3", 12), [
                {"provider": "codex", "id": SECOND, "title": "세션 제목"},
                {"provider": "codex", "id": FIRST, "title": "이전 제목"},
            ])
            self.assertEqual(sessions.history(db, "p2", "t1", 99), [])

    def test_migration_preserves_history_and_does_not_overwrite_new_data(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            legacy = root / "mods/menu-files/data"
            destination = root / "data/menu-files/codex-sessions"
            filename = "codex-sessions.sqlite"
            record_codex(legacy / filename, "t1", 10, FIRST, "기존 세션")
            sessions.bind_pane(legacy / filename, "p1", "t1", 10)

            sessions.migrate_data(legacy, destination)
            self.assertFalse(legacy.exists())
            self.assertEqual(sessions.history(destination / filename, "p1", "t2", 11), [
                {"provider": "codex", "id": FIRST, "title": "기존 세션"},
            ])

            record_codex(legacy / filename, "t3", 12, SECOND)
            sessions.migrate_data(legacy, destination)
            self.assertEqual(sessions.history(destination / filename, "p1", "t2", 11), [
                {"provider": "codex", "id": FIRST, "title": "기존 세션"},
            ])

    def test_record_rejects_text_that_is_not_a_session_id(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "history.sqlite"
            with self.assertRaises(ValueError):
                record_codex(db, "t1", 10, FIRST + "\n")
            self.assertEqual([r["id"] for r in sessions.history(db, None, "t1", 10)], [])


if __name__ == "__main__":
    unittest.main()
