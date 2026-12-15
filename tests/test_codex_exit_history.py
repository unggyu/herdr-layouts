import importlib.util
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "payload/mods/menu-files/codex_sessions.py"
SPEC = importlib.util.spec_from_file_location("codex_sessions", SCRIPT)
sessions = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(sessions)
THREAD = "01a278d3-814d-78f3-bbab-60f43ac8ff81"
SHELL = {"foreground": {"name": "bash"}}


class CodexExitHistoryTests(unittest.TestCase):
    def test_verified_reconnect_banner_after_exit(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            (home / ".codex").mkdir()
            database = home / ".codex/state_5.sqlite"
            with sqlite3.connect(database) as connection:
                connection.execute("CREATE TABLE threads (id, name, title, archived, source)")
                connection.execute("INSERT INTO threads VALUES (?, '', 'Saved title', 0, 'vscode')", (THREAD,))

            with patch.object(sessions.Path, "home", return_value=home), patch.object(sessions, "output") as read:
                for message in ("To reconnect, run:", "To continue this session, run:"):
                    read.return_value = json.dumps({"text": f"{message}\n  \x1b[36mcodex resume {THREAD}\x1b[39m\n"})
                    self.assertEqual(sessions.guest_exit_session("t3y", SHELL), (THREAD, "Saved title"))

                read.return_value = json.dumps({"text": f"$ codex resume {THREAD}"})
                self.assertIsNone(sessions.guest_exit_session("t3y", SHELL))

                read.return_value = json.dumps({"text": "To reconnect, run:\n  codex resume 00000000-0000-0000-0000-000000000000"})
                self.assertIsNone(sessions.guest_exit_session("t3y", SHELL))

    def test_active_codex_does_not_read_shell_scrollback(self):
        with patch.object(sessions, "output") as read:
            self.assertIsNone(sessions.guest_exit_session("t3y", {"foreground": {"name": "codex"}}))
            read.assert_not_called()
