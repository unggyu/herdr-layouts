import importlib.util
from io import StringIO
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
from types import SimpleNamespace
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
                    self.assertEqual(sessions.guest_exit_session("t3y", SHELL), ("codex", THREAD, "Saved title"))

                read.return_value = json.dumps({"text": f"$ codex resume {THREAD}"})
                self.assertIsNone(sessions.guest_exit_session("t3y", SHELL))

                read.return_value = json.dumps({"text": "To reconnect, run:\n  codex resume 00000000-0000-0000-0000-000000000000"})
                self.assertIsNone(sessions.guest_exit_session("t3y", SHELL))

    def test_active_codex_does_not_read_shell_scrollback(self):
        with patch.object(sessions, "output") as read:
            self.assertIsNone(sessions.guest_exit_session("t3y", {"foreground": {"name": "codex"}}))
            read.assert_not_called()


class ProtectedCodexTests(unittest.TestCase):
    def test_protected_process_requires_exact_foreground_pty_and_ancestor(self):
        process = {"pid": 52, "protected": True, "tty": "33000", "group": "52"}
        term = {"pid": 51}
        stat = ["S", "1", "51", "51", "33000", "52"]
        with patch.dict(sessions.os.environ, {"HC_SESSION": "wsl-images"}), \
             patch.object(sessions, "descendant", return_value=True) as descendant, \
             patch.object(sessions.os, "readlink", return_value="/workspace"), \
             patch.object(sessions.Path, "read_text", return_value="HC_TERMINAL_ID=t44\0HC_SESSION=wsl-images"):
            self.assertIsNone(sessions.pane_process("t44", term, dict(process, tty="33001"), stat))
            self.assertIsNone(sessions.pane_process("t44", term, dict(process, group="53"), stat))
            descendant.assert_not_called()
            self.assertIsNone(sessions.pane_process("t45", term, process, stat))
            self.assertEqual(sessions.pane_process("t44", term, process, stat)["cwd"], "/workspace")
            descendant.return_value = False
            self.assertIsNone(sessions.pane_process("t44", term, process, stat))


class ScanStorageTests(unittest.TestCase):
    def test_repeated_observation_keeps_history_order_and_file_unchanged(self):
        second = "01a278d3-814d-78f3-bbab-60f43ac8ff82"
        key = ("t44", 123)
        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory) / "history.sqlite"
            bindings = {key: "pane"}
            titles = {("codex", THREAD): "First", ("codex", second): "Second"}
            self.assertEqual(sessions.persist_scan(db, bindings, [(*key, "codex", THREAD)], titles), 1)
            self.assertEqual(sessions.persist_scan(db, bindings, [(*key, "codex", second)], titles), 1)
            before = db.stat().st_mtime_ns
            self.assertEqual(sessions.persist_scan(db, bindings, [(*key, "codex", second)], titles), 0)
            self.assertEqual(db.stat().st_mtime_ns, before)
            self.assertEqual([row["id"] for row in sessions.history(db, "pane", *key)], [second, THREAD])
            self.assertEqual(sessions.persist_scan(db, bindings, [(*key, "codex", THREAD)], titles), 1)
            self.assertEqual([row["id"] for row in sessions.history(db, "pane", *key)], [THREAD, second])

    def test_existing_unversioned_history_is_preserved(self):
        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory) / "history.sqlite"
            with sqlite3.connect(db) as old:
                old.execute("CREATE TABLE sessions (terminal TEXT, created INTEGER, session_id TEXT, seen INTEGER, PRIMARY KEY (terminal, created, session_id))")
                old.execute("INSERT INTO sessions VALUES ('t44', 123, ?, 1)", (THREAD,))
            self.assertEqual(sessions.history(db, "pane", "t44", 123), [{"provider": "codex", "id": THREAD, "title": None}])

    def test_mixed_history_restores_each_provider_and_pastes_only_ids(self):
        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory) / "history.sqlite"
            with sqlite3.connect(db) as old:
                old.executescript("""CREATE TABLE sessions (terminal, created, session_id, seen);
                    CREATE TABLE session_titles (session_id, title);
                    PRAGMA user_version = 1;""")
                old.execute("INSERT INTO sessions VALUES ('t44', 123, ?, 1)", (THREAD,))
                old.execute("INSERT INTO session_titles VALUES (?, 'Codex title')", (THREAD,))
            bindings = {("t44", 123): "pane1", ("t45", 123): "pane2"}
            sessions.persist_scan(db, bindings, [("t45", 123, "claude", THREAD)],
                                  {("claude", THREAD): "Claude title"})
            expected = [("t44", "codex", "Codex title"), ("t45", "claude", "Claude title")]
            targets = [{"terminal": address, "pane": bindings[address, 123]} for address, _, _ in expected]
            for address, provider, title in expected:
                self.assertEqual(sessions.history(db, bindings[address, 123], address, 123),
                                 [{"provider": provider, "id": THREAD, "title": title}])

            term = {"state": "live", "created_ms": 123}
            connection = SimpleNamespace(p=SimpleNamespace(stdin=StringIO()))
            inputs = {address: [] for address, _, _ in expected}

            def send(_connection, address, items, _deadline):
                inputs[address].append(items)

            with patch.object(sessions, "DB", db), patch.object(sessions, "get_terminal", return_value=term), \
                 patch.object(sessions, "collect"), patch.object(sessions, "empty_shell", return_value=True), \
                 patch.dict(sys.modules, {"terminal_input": SimpleNamespace(Conn=lambda: connection, type_into=send)}):
                self.assertEqual(sessions.paste(targets, resume=True)["pasted"], 2)
                self.assertEqual(sessions.paste([{**targets[1], "id": THREAD, "provider": "claude"}])["pasted"], 1)
            self.assertEqual(inputs["t44"], [[{"text": f"\x1b[200~codex resume {THREAD}\x1b[201~"},
                                              {"key": "enter", "mods": 0}]])
            self.assertEqual(inputs["t45"], [[{"text": f"\x1b[200~claude --resume {THREAD}\x1b[201~"},
                                              {"key": "enter", "mods": 0}], [{"text": THREAD}]])


class ClaudeSessionTests(unittest.TestCase):
    def test_live_registry_matches_process_start(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            (home / "sessions").mkdir()
            proc = {"pid": 42, "start": "1000", "env": {"CLAUDE_CONFIG_DIR": directory}}
            registry = home / "sessions/42.json"
            metadata = {"pid": 42, "procStart": "1000", "sessionId": THREAD, "kind": "interactive", "name": "Example"}
            registry.write_text(json.dumps(metadata))
            self.assertEqual(sessions.resolve_claude(proc)["id"], THREAD)
            self.assertIsNone(sessions.resolve_claude({**proc, "start": "2000"}))
            registry.write_text(json.dumps({**metadata, "kind": "background"}))
            self.assertIsNone(sessions.resolve_claude(proc))

    def test_exit_banner_requires_a_session_in_the_shell_project(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "projects/-workspace-repo"
            project.mkdir(parents=True)
            with patch.object(sessions, "output", return_value=json.dumps(
                    {"text": f"To resume, run:  claude --resume {THREAD}\n"})), \
                 patch.object(sessions.os, "readlink", return_value="/workspace/repo"), \
                 patch.object(sessions.Path, "read_text", return_value=f"CLAUDE_CONFIG_DIR={directory}\0"):
                term = {**SHELL, "pid": 42}
                self.assertIsNone(sessions.guest_exit_session("t44", term))
                (project / f"{THREAD}.jsonl").touch()
                self.assertEqual(sessions.guest_exit_session("t44", term), ("claude", THREAD, None))
