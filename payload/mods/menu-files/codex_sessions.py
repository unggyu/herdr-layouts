"""Record Codex IDs for Windows Herdr terminals running WSL."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from collect_codex import UUID

DATA = ROOT / "data"
DB = DATA / "codex-sessions.sqlite"
HC = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs/herdr-core/hc.exe"
WSL = Path(os.environ.get("SystemRoot", "__WINDOWS_ROOT__")) / "System32/wsl.exe"
FLAGS = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
TERMINAL = re.compile(r"t[0-9a-z]+")


def connect(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.executescript("""CREATE TABLE IF NOT EXISTS sessions (
        terminal TEXT, created INTEGER, session_id TEXT, seen INTEGER,
        PRIMARY KEY (terminal, created, session_id)
    );
    CREATE TABLE IF NOT EXISTS pane_bindings (
        terminal TEXT, created INTEGER, pane TEXT,
        PRIMARY KEY (terminal, created)
    );
    CREATE TABLE IF NOT EXISTS session_titles (
        session_id TEXT PRIMARY KEY, title TEXT
    );""")
    return db


def save_titles(path, titles):
    with closing(connect(path)) as db, db:
        db.executemany("""INSERT INTO session_titles VALUES (?, ?)
            ON CONFLICT (session_id) DO UPDATE SET title=excluded.title""",
            ((session_id, title.strip()) for session_id, title in titles.items() if title and title.strip()))


def record(path, terminal, created, session_id, title=None):
    if not UUID.fullmatch(session_id):
        raise ValueError("Invalid Codex session ID")
    with closing(connect(path)) as db, db:
        db.execute("""INSERT INTO sessions VALUES (?, ?, ?, ?)
            ON CONFLICT (terminal, created, session_id) DO UPDATE SET seen=excluded.seen""",
            (terminal, created, session_id, time.time_ns()))
    if title:
        save_titles(path, {session_id: title})


def bind_pane(path, pane, terminal, created):
    with closing(connect(path)) as db, db:
        db.execute("""INSERT INTO pane_bindings VALUES (?, ?, ?)
            ON CONFLICT (terminal, created) DO UPDATE SET pane=excluded.pane""",
            (terminal, created, pane))


def history(path, pane, terminal, created):
    if not path.is_file():
        return []
    with closing(connect(path)) as db:
        rows = db.execute("""SELECT s.session_id, t.title FROM sessions s
            LEFT JOIN pane_bindings p USING (terminal, created)
            LEFT JOIN session_titles t USING (session_id)
            WHERE (s.terminal=? AND s.created=?) OR p.pane=?
            GROUP BY s.session_id ORDER BY MAX(s.seen) DESC""",
            (terminal, created, pane))
        return [{"id": session_id, "title": title} for session_id, title in rows]


def missing_titles(path):
    if not path.is_file():
        return []
    with closing(connect(path)) as db:
        return [row[0] for row in db.execute("""SELECT DISTINCT s.session_id
            FROM sessions s LEFT JOIN session_titles t USING (session_id) WHERE t.title IS NULL""")]


def output(*args, timeout=12, data=None):
    return subprocess.run(
        [str(a) for a in args], input=data, capture_output=True, timeout=timeout,
        check=True, **FLAGS,
    ).stdout


def get_terminal(address):
    if not TERMINAL.fullmatch(address):
        raise ValueError("Unsupported Herdr terminal")
    return json.loads(output(HC, "get", address, "--json"))


def inspect_terminal(address):
    try:
        term = get_terminal(address)
        if not term.get("pid") or not term.get("created_ms") or not term.get("labels", {}).get("herdr.tab"):
            return None
        info = {"address": address, "pid": term["pid"], "created": term["created_ms"]}
        if (term.get("foreground") or {}).get("name", "").lower() == "wsl.exe":
            info.update(title=term.get("title", ""),
                        screen_text=output(HC, "read", address, "--lines", "0").decode("utf-8", errors="replace"))
        return info
    except (ValueError, OSError, subprocess.SubprocessError):
        return None


def collect(panes):
    # One scan per app home, including during a live layout reload.
    import msvcrt

    DATA.mkdir(parents=True, exist_ok=True)
    with (DATA / "scan.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return 0
        return scan(panes)


def scan(panes):
    live = json.loads(output(HC, "ls", "--json"))["terminals"]
    addresses = [t["address"] for t in live if t.get("state") == "live" and TERMINAL.fullmatch(t["address"])]
    with ThreadPoolExecutor(max_workers=6) as pool:
        terminals = {t["address"]: t for t in pool.map(inspect_terminal, addresses) if t}
    for address, pane in panes.items():
        if address in terminals:
            bind_pane(DB, pane, address, terminals[address]["created"])
    unknown_titles = missing_titles(DB)
    terminals = {address: term for address, term in terminals.items() if "screen_text" in term}
    if not terminals and not unknown_titles:
        return 0

    raw = output(WSL, "--list", "--running", "--quiet")
    distros = raw.decode("utf-16-le" if b"\0" in raw else "utf-8").lstrip("\ufeff").splitlines()
    drive, tail = os.path.splitdrive(str(ROOT / "collect_codex.py"))
    script = "/mnt/" + drive[0].lower() + tail.replace("\\", "/")
    cache_path = DATA / "process-cache.json"
    cache = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.is_file() else {}
    updated = {}
    count = 0
    for distro in filter(None, map(str.strip, distros)):
        if distro.startswith("docker-"):
            continue
        request = {**cache.get(distro, {}), "terminals": list(terminals.values()),
                   "missing_titles": unknown_titles}
        try:
            result = json.loads(output(WSL, "-d", distro, "--exec", "/usr/bin/python3", script,
                                       timeout=90, data=json.dumps(request).encode("utf-8")))
        except (ValueError, OSError, subprocess.SubprocessError):
            continue
        updated[distro] = {key: result[key] for key in ("boot_id", "process_cache")}
        if result.get("titles"):
            save_titles(DB, result["titles"])
        for row in result["records"]:
            address = row["terminal"]
            if row["session_id"] and address in terminals:
                record(DB, address, terminals[address]["created"], row["session_id"], row.get("title"))
                count += 1
    temporary = cache_path.with_suffix(".tmp")
    temporary.write_text(json.dumps(updated), encoding="utf-8")
    temporary.replace(cache_path)
    return count


def paste(targets, tab):
    sys.path.insert(0, str(ROOT.parent / "wsl-clipboard"))
    from terminal_input import Conn, type_into

    ready = {}
    skipped = 0
    errors = {}
    for target in targets:
        address, pane = target["terminal"], target["pane"]
        if address in ready:
            continue
        try:
            term = get_terminal(address)
            created = term["created_ms"]
            if term["state"] != "live" or (tab and term.get("labels", {}).get("herdr.tab") != tab):
                raise ValueError("터미널이 현재 탭에서 입력 가능한 상태가 아닙니다.")
            if "created" in target and target["created"] != str(created):
                raise ValueError("터미널이 변경됐습니다. 메뉴를 다시 여세요.")
            rows = history(DB, pane, address, created)
            if not rows:
                skipped += 1
                continue
            session_id = target.get("id", rows[0]["id"])
            if not UUID.fullmatch(session_id) or all(row["id"] != session_id for row in rows):
                raise ValueError("해당 세션 기록을 찾을 수 없습니다.")
            ready[address] = session_id
        except (OSError, ValueError, RuntimeError, KeyError, subprocess.SubprocessError) as error:
            errors[address] = str(error)

    if not ready:
        return {"pasted": 0, "skipped": skipped, "errors": errors}

    connection = Conn()
    try:
        def send(item):
            address, session_id = item
            try:
                type_into(connection, address, [{"text": session_id}], time.time() + 25)
                return address, None
            except (OSError, ValueError, RuntimeError) as error:
                return address, str(error)

        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(send, ready.items()))
    finally:
        connection.p.stdin.close()
    errors.update((address, error) for address, error in results if error is not None)
    return {"pasted": sum(error is None for _, error in results), "skipped": skipped, "errors": errors}


def main():
    action, *args = sys.argv[1:]
    if action == "scan":
        return {"recorded": collect(json.loads(args[0]))}
    if action == "list":
        address, pane = args
        created = get_terminal(address)["created_ms"]
        if pane:
            bind_pane(DB, pane, address, created)
        return {"sessions": history(DB, pane, address, created), "created": str(created)}
    if action == "paste":
        request = json.loads(args[0])
        return paste(request["targets"], request.get("tab"))
    raise ValueError("Invalid Codex session action")


if __name__ == "__main__":
    try:
        print(json.dumps(main()))
    except (OSError, ValueError, RuntimeError, KeyError, sqlite3.Error, subprocess.SubprocessError) as error:
        print(json.dumps({"error": str(error)}))
        sys.exit(1)
