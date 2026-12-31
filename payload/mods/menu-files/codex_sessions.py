"""Record Codex and Claude Code session IDs for Herdr terminals running WSL."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import shutil
import subprocess
import sys
import time

# Python bytecode in the mod directory would also trigger Herdr reloads.
if __name__ == "__main__":
    sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from collect_codex import UUID, claude_home, find_titles, load_threads, processes, resolve, resolve_claude

DATA = ROOT.parent.parent / "data" / "menu-files" / "codex-sessions"
DB = DATA / "codex-sessions.sqlite"
HC = (Path(os.environ.get("LOCALAPPDATA", "")) / "Programs/herdr-core/hc.exe"
      if os.name == "nt" else (shutil.which("herdr-core") or shutil.which("hc") or "hc"))
WSL = Path(os.environ.get("SystemRoot", "__WINDOWS_ROOT__")) / "System32/wsl.exe"
FLAGS = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
SCAN_INTERVAL = 30
TERMINAL = re.compile(r"t[0-9a-z]+")
SHELLS = {"bash", "sh", "zsh", "fish", "dash", "ksh", "nu"}
RESUME_COMMANDS = {"codex": "codex resume", "claude": "claude --resume"}
EXIT_BANNER = re.compile(
    r"^(?:(?:To reconnect, run:|To continue this session, run:)[ \t]*\n[ \t]+(codex) resume"
    r"|To resume, run:[ \t]*(?:\n[ \t]*)?(claude) --resume) ([a-f0-9-]{36})[ \t]*$",
    re.MULTILINE,
)


def migrate_data(source, destination):
    """Move existing history out of the watched mod directory."""
    if destination.exists() or not source.is_dir():
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    # A background scan and the menu can start at the same time.
    try:
        source.rename(destination)
    except OSError:
        if not destination.is_dir():
            raise


def connect(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    if db.execute("PRAGMA user_version").fetchone()[0] < 2:
        with db:
            db.execute("BEGIN IMMEDIATE")
            # The menu and background scanner may open the database together.
            if db.execute("PRAGMA user_version").fetchone()[0] < 2:
                tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                for name in ("sessions", "session_titles"):
                    if name in tables:
                        db.execute(f"ALTER TABLE {name} RENAME TO {name}_v1")
                db.execute("""CREATE TABLE sessions (
                    terminal TEXT, created INTEGER, provider TEXT, session_id TEXT, seen INTEGER,
                    PRIMARY KEY (terminal, created, provider, session_id)
                )""")
                db.execute("""CREATE TABLE session_titles (
                    provider TEXT, session_id TEXT, title TEXT, PRIMARY KEY (provider, session_id)
                )""")
                db.execute("""CREATE TABLE IF NOT EXISTS pane_bindings (
                    terminal TEXT, created INTEGER, pane TEXT, PRIMARY KEY (terminal, created)
                )""")
                if "sessions" in tables:
                    db.execute("""INSERT INTO sessions SELECT terminal, created, 'codex', session_id, seen
                                  FROM sessions_v1""")
                    db.execute("DROP TABLE sessions_v1")
                if "session_titles" in tables:
                    db.execute("INSERT INTO session_titles SELECT 'codex', session_id, title FROM session_titles_v1")
                    db.execute("DROP TABLE session_titles_v1")
                db.execute("PRAGMA user_version = 2")
    return db


def persist_scan(path, bindings, records, titles):
    if not bindings and not records and not titles:
        return 0
    with closing(connect(path)) as db:
        db.execute("BEGIN")
        current_panes = {(terminal, created): pane for terminal, created, pane in
                         db.execute("SELECT terminal, created, pane FROM pane_bindings")}
        current_titles = {(provider, session): title for provider, session, title in
                          db.execute("SELECT provider, session_id, title FROM session_titles")}
        latest = {(terminal, created): (provider, session) for terminal, created, provider, session in db.execute(
            "SELECT terminal, created, provider, session_id FROM sessions ORDER BY seen")}
        db.commit()

        bindings = [(address, created, pane) for (address, created), pane in bindings.items()
                    if current_panes.get((address, created)) != pane]
        titles = [(*key, title.strip()) for key, title in titles.items()
                  if title and title.strip() and current_titles.get(key) != title.strip()]
        changed = []
        stamp = time.time_ns()
        for address, created, provider, session in records:
            if provider not in RESUME_COMMANDS or not UUID.fullmatch(session):
                raise ValueError("Invalid session")
            key = (address, created)
            if latest.get(key) != (provider, session):
                changed.append((*key, provider, session, stamp + len(changed)))
                latest[key] = (provider, session)
        if not bindings and not titles and not changed:
            return 0

        with db:
            db.executemany("""INSERT INTO pane_bindings VALUES (?, ?, ?)
                ON CONFLICT (terminal, created) DO UPDATE SET pane=excluded.pane
                WHERE pane_bindings.pane IS NOT excluded.pane""", bindings)
            db.executemany("""INSERT INTO session_titles VALUES (?, ?, ?)
                ON CONFLICT (provider, session_id) DO UPDATE SET title=excluded.title
                WHERE session_titles.title IS NOT excluded.title""", titles)
            db.executemany("""INSERT INTO sessions VALUES (?, ?, ?, ?, ?)
                ON CONFLICT (terminal, created, provider, session_id) DO UPDATE SET seen=excluded.seen
                WHERE sessions.seen < excluded.seen""", changed)
        return len(changed)


def bind_pane(path, pane, terminal, created):
    with closing(connect(path)) as db, db:
        existing = db.execute("SELECT pane FROM pane_bindings WHERE terminal=? AND created=?",
                              (terminal, created)).fetchone()
        if existing != (pane,):
            db.execute("""INSERT INTO pane_bindings VALUES (?, ?, ?)
                ON CONFLICT (terminal, created) DO UPDATE SET pane=excluded.pane
                WHERE pane_bindings.pane IS NOT excluded.pane""", (terminal, created, pane))


def history(path, pane, terminal, created):
    if not path.is_file():
        return []
    with closing(connect(path)) as db:
        rows = db.execute("""SELECT s.provider, s.session_id, t.title FROM sessions s
            LEFT JOIN pane_bindings p USING (terminal, created)
            LEFT JOIN session_titles t USING (provider, session_id)
            WHERE (s.terminal=? AND s.created=?) OR p.pane=?
            GROUP BY s.provider, s.session_id ORDER BY MAX(s.seen) DESC""",
            (terminal, created, pane))
        return [{"provider": provider, "id": session_id, "title": title}
                for provider, session_id, title in rows]


def missing_titles(path):
    if not path.is_file():
        return []
    with closing(connect(path)) as db:
        return [row[0] for row in db.execute("""SELECT DISTINCT s.session_id
            FROM sessions s LEFT JOIN session_titles t USING (provider, session_id)
            WHERE s.provider = 'codex' AND t.title IS NULL""")]


def output(*args, timeout=12, data=None):
    return subprocess.run(
        [str(a) for a in args], input=data, capture_output=True, timeout=timeout,
        check=True, **FLAGS,
    ).stdout


def get_terminal(address):
    if not TERMINAL.fullmatch(address):
        raise ValueError("Unsupported Herdr terminal")
    return json.loads(output(HC, "get", address, "--json"))


def runs_wsl(term):
    return (term.get("foreground") or {}).get("name", "").lower() == "wsl.exe"


def inspect_terminal(address):
    try:
        term = get_terminal(address)
    except (ValueError, OSError, subprocess.SubprocessError):
        return None
    if (term.get("state") != "live" or not term.get("pid") or not term.get("created_ms")
            or not term.get("labels", {}).get("herdr.tab")):
        return None
    info = {"address": address, "pid": term["pid"], "created": term["created_ms"]}
    if runs_wsl(term):
        info.update(title=term.get("title", ""), screen_text="")
        try:
            info["screen_text"] = output(HC, "read", address, "--lines", "0").decode("utf-8", errors="replace")
        except (OSError, subprocess.SubprocessError):
            pass
    return info


def collect(panes, *, targets=None):
    # One scan per app home, including during a live layout reload.
    if os.name != "nt":
        return scan_guest(panes, targets)
    import msvcrt

    DATA.mkdir(parents=True, exist_ok=True)
    with (DATA / "scan.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            # An interactive request can wait for the periodic scan already in progress.
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK if targets is not None else msvcrt.LK_NBLCK, 1)
        except OSError:
            return 0
        return scan(panes, targets=targets)


def scan(panes, *, targets=None):
    if targets is None:
        live = json.loads(output(HC, "ls", "--json"))["terminals"]
        targets = [t["address"] for t in live if t.get("state") == "live"]
    addresses = [address for address in targets if TERMINAL.fullmatch(address)]
    with ThreadPoolExecutor(max_workers=6) as pool:
        terminals = {t["address"]: t for t in pool.map(inspect_terminal, addresses) if t}
    bindings = {(address, terminals[address]["created"]): pane
                for address, pane in panes.items() if address in terminals and pane}
    unknown_titles = missing_titles(DB)
    terminals = {address: term for address, term in terminals.items() if "screen_text" in term}
    if not terminals and not unknown_titles:
        return persist_scan(DB, bindings, [], {})

    raw = output(WSL, "--list", "--running", "--quiet")
    distros = raw.decode("utf-16-le" if b"\0" in raw else "utf-8").lstrip("\ufeff").splitlines()
    drive, tail = os.path.splitdrive(str(ROOT / "collect_codex.py"))
    script = "/mnt/" + drive[0].lower() + tail.replace("\\", "/")
    cache_path = DATA / "process-cache.json"
    try:
        cache = json.loads(cache_path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        cache = {}
    records, titles = [], {}
    old_cache = cache.copy()
    for distro in filter(None, map(str.strip, distros)):
        if distro.startswith("docker-"):
            continue
        request = {**cache.get(distro, {}), "terminals": list(terminals.values()),
                   "missing_titles": unknown_titles}
        try:
            result = json.loads(output(WSL, "-d", distro, "--exec", "/usr/bin/python3", script,
                                       timeout=90, data=json.dumps(request).encode("utf-8")))
        except (ValueError, OSError, subprocess.SubprocessError) as error:
            print(f"Session inventory failed in {distro}: {error}", file=sys.stderr)
            continue
        cache[distro] = {key: result[key] for key in ("boot_id", "process_cache")}
        titles.update({("codex", session): title for session, title in result.get("titles", {}).items()})
        for row in result["records"]:
            address, session = row["terminal"], row["session_id"]
            if session and address in terminals:
                provider = row["provider"]
                records.append((address, terminals[address]["created"], provider, session))
                if row.get("title"):
                    titles[provider, session] = row["title"]
    if cache != old_cache:
        temporary = cache_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(cache), encoding="utf-8")
        temporary.replace(cache_path)
    return persist_scan(DB, bindings, records, titles)


def descendant(pid, root):
    while pid > 1:
        if pid == root:
            return True
        try:
            fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
            pid = int(fields[1])
        except (OSError, ValueError, IndexError):
            return False
    return False


def pane_process(address, term, proc, pane_stat):
    session = os.environ.get("HC_SESSION", "default")
    if not proc.get("protected"):
        env = proc["env"]
        if env.get("HC_TERMINAL_ID") == address and env.get("HC_SESSION", "default") == session:
            return proc if descendant(proc["pid"], term["pid"]) else None
        return None
    if not pane_stat or proc["tty"] != pane_stat[4] or proc["group"] != pane_stat[5]:
        return None
    if not descendant(proc["pid"], term["pid"]):
        return None
    # Linux hides cwd and environ after Codex sets PR_SET_DUMPABLE=0.
    # A descendant in this exact PTY's foreground group still belongs to the pane.
    root = Path(f"/proc/{term['pid']}")
    try:
        cwd = os.readlink(root / "cwd")
        env = dict(item.split("=", 1) for item in (root / "environ").read_text().split("\0") if "=" in item)
    except (OSError, ValueError):
        return None
    if env.get("HC_TERMINAL_ID") != address or env.get("HC_SESSION", "default") != session:
        return None
    return {**proc, "cwd": cwd, "env": env}


def guest_shell_thread(terminal):
    try:
        env = dict(item.split("=", 1) for item in
                   Path(f"/proc/{terminal['pid']}/environ").read_text().split("\0") if "=" in item)
    except (OSError, ValueError):
        return None
    session = env.get("HERDR_MIGRATED_THREAD", "")
    return session if UUID.fullmatch(session) else None


def guest_exit_session(address, term):
    if foreground_name(term) not in SHELLS:
        return None
    try:
        screen = json.loads(output(HC, "read", address, "--json", "--lines", "40", timeout=3))["text"]
        screen = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", screen).replace("\r\n", "\n")
        last = None
        for match in EXIT_BANNER.finditer(screen):
            last = match
        if not last or not UUID.fullmatch(last[3]):
            return None
        session_id = last[3]
        if last[2]:
            shell = Path(f"/proc/{term['pid']}")
            cwd = os.readlink(shell / "cwd")
            env = dict(item.split("=", 1) for item in
                       (shell / "environ").read_text().split("\0") if "=" in item)
            project = re.sub(r"[^a-zA-Z0-9]", "-", cwd)
            transcript = claude_home(env) / "projects" / project / f"{session_id}.jsonl"
            if transcript.is_file():
                return "claude", session_id, None
            return None
        home = Path.home() / ".codex" / "state_5.sqlite"
        with closing(sqlite3.connect(f"{home.as_uri()}?mode=ro", uri=True, timeout=2)) as db:
            row = db.execute("""SELECT id, COALESCE(NULLIF(name, ''), title) FROM threads
                WHERE id = ? AND archived = 0 AND source IN ('cli', 'vscode')""", (session_id,)).fetchone()
            return ("codex", *row) if row else None
    except (OSError, ValueError, KeyError, subprocess.SubprocessError, sqlite3.Error):
        return None


def scan_guest(panes, targets):
    import fcntl

    # Keep scheduling traffic on the guest filesystem. The history database
    # stays shared with the Windows-side menus and earlier installations.
    profile = f"{DATA.absolute()}:{os.environ.get('HC_SESSION', 'default')}"
    key = hashlib.sha256(profile.encode()).hexdigest()[:24]
    lock_dir = Path.home() / ".cache" / "herdr-codex-scan"
    lock_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (lock_dir / key).open("a+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | (0 if targets is not None else fcntl.LOCK_NB))
        except BlockingIOError:
            return 0
        if targets is None:
            now = time.monotonic()
            lock.seek(0)
            try:
                last = float(lock.read())
            except ValueError:
                last = now - SCAN_INTERVAL
            if 0 <= now - last < SCAN_INTERVAL:
                return 0
            lock.seek(0)
            lock.truncate()
            lock.write(str(now))
            lock.flush()
        addresses = targets if targets is not None else list(panes)
        agents = processes(include_protected=True)
        thread_cache = {}
        bindings, records, titles = {}, [], {}
        for address in addresses:
            try:
                term = get_terminal(address)
            except (OSError, ValueError, subprocess.SubprocessError):
                continue
            if term.get("state") != "live" or not term.get("pid"):
                continue
            created = term["created_ms"]
            if pane := panes.get(address):
                bindings[address, created] = pane
            try:
                pane_stat = Path(f"/proc/{term['pid']}/stat").read_text().rsplit(")", 1)[1].split()
            except OSError:
                continue
            candidates = [candidate for proc in agents
                          if (candidate := pane_process(address, term, proc, pane_stat)) is not None]
            for proc in candidates:
                provider = proc["provider"]
                if provider == "claude":
                    resolved = resolve_claude(proc)
                else:
                    if not any(UUID.fullmatch(arg) for arg in proc["argv"][1:]):
                        try:
                            term["screen_text"] = output(HC, "read", address, "--lines", "0", timeout=3).decode("utf-8", "replace")
                        except (OSError, subprocess.SubprocessError):
                            term["screen_text"] = ""
                    home = proc["env"].get("CODEX_HOME", str(Path.home() / ".codex"))
                    if home not in thread_cache:
                        thread_cache[home] = load_threads(home)
                    resolved, _ = resolve(proc, term, rows=thread_cache[home])
                if resolved:
                    records.append((address, created, provider, resolved["id"]))
                    titles[provider, resolved["id"]] = resolved["name"] or resolved["title"]
                    break
            else:
                exited = guest_exit_session(address, term) if targets is not None else None
                if exited:
                    provider, session, title = exited
                    previous = history(DB, panes.get(address), address, created)
                    if not any(row["provider"] == provider and row["id"] == session for row in previous):
                        if get_terminal(address)["created_ms"] == created:
                            records.append((address, created, provider, session))
                            titles[provider, session] = title
                    continue
                if session := guest_shell_thread(term):
                    if not any(row["provider"] == "codex" and row["id"] == session
                               for row in history(DB, panes.get(address), address, created)):
                        found = find_titles([str(Path.home() / ".codex")], {session})
                        if session in found:
                            records.append((address, created, "codex", session))
                            titles["codex", session] = found[session]
        return persist_scan(DB, bindings, records, titles)


def list_sessions(address, pane):
    term = get_terminal(address)
    created = term["created_ms"]
    if pane:
        bind_pane(DB, pane, address, created)
    rows = history(DB, pane, address, created)
    guest = os.name != "nt"
    if term["state"] == "live" and (guest or (not rows and runs_wsl(term))):
        collect({address: pane} if pane else {}, targets=[address])
        if get_terminal(address)["created_ms"] != created:
            raise ValueError("터미널이 변경됐습니다. 메뉴를 다시 여세요.")
        rows = history(DB, pane, address, created)
    return {"sessions": rows, "created": str(created)}


def tab_sessions(targets):
    def inspect(target):
        address, pane = target["terminal"], target["pane"]
        try:
            term = get_terminal(address)
        except (ValueError, OSError, subprocess.SubprocessError):
            return None
        created = term["created_ms"]
        bind_pane(DB, pane, address, created)
        return {"terminal": address, "pane": pane, "created": str(created),
                "sessions": history(DB, pane, address, created),
                "scan": term["state"] == "live" and (os.name != "nt" or runs_wsl(term))}

    with ThreadPoolExecutor(max_workers=6) as pool:
        rows = [row for row in pool.map(inspect, targets) if row]
    missing = {row["terminal"]: row["pane"] for row in rows if not row["sessions"] and row["scan"]}
    if missing:
        collect(missing, targets=list(missing))
        for row in rows:
            if row["terminal"] in missing:
                row["sessions"] = history(DB, row["pane"], row["terminal"], int(row["created"]))
    return {"panes": rows}


def foreground_name(term):
    foreground = (term.get("foreground") or {}).get("name", "").lower()
    if not foreground and os.name != "nt" and term.get("pid"):
        # A shell with no foreground child may not have a foreground record.
        proc = Path(f"/proc/{term['pid']}")
        try:
            fields = (proc / "stat").read_text().rsplit(")", 1)[1].split()
            if fields[2] == fields[5]:
                foreground = (proc / "comm").read_text().strip()
        except (OSError, IndexError):
            pass
    return foreground


def empty_shell(terminal, term):
    foreground = foreground_name(term)
    shell = foreground == "wsl.exe" if os.name == "nt" else foreground in SHELLS
    if not shell:
        return False
    screen = output(HC, "read", terminal, "--lines", "0", timeout=4).decode("utf-8", "replace")
    lines = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", screen).splitlines()
    prompt = next((line.strip() for line in reversed(lines) if line.strip()), "")
    # Never enter a command into a running tool or a shell with a visible draft.
    # Core screen capture can join a prompt with its redraw on the same line.
    # Accept only exact repeats, with no trailing draft text.
    return bool(re.fullmatch(
        r"(?P<ps1>[\w.-]+@[\w.-]+:[^$#]*[#$]|(?:bash|sh)-[\d.]+[#$]|[❯%])"
        r"(?:[ \t]*(?P=ps1))*",
        prompt,
    ))


def paste(targets, *, resume=False):
    sys.path.insert(0, str(ROOT.parent / "wsl-clipboard"))
    from terminal_input import Conn, type_into

    ready = {}
    missing = {}
    errors = {}
    def prepare(target, *, retry=True):
        address, pane = target["terminal"], target["pane"]
        if address in ready:
            return
        try:
            term = get_terminal(address)
            created = term["created_ms"]
            if term["state"] != "live":
                raise ValueError("터미널이 입력 가능한 상태가 아닙니다.")
            if "created" in target and target["created"] != str(created):
                raise ValueError("터미널이 변경됐습니다. 메뉴를 다시 여세요.")
            rows = history(DB, pane, address, created)
            if (retry and "id" not in target and (not rows or resume and os.name != "nt")
                    and (os.name != "nt" or runs_wsl(term))):
                missing[address] = {**target, "created": str(created)}
                return
            if not rows and "id" not in target:
                return
            session_id = target.get("id") if "id" in target else rows[0]["id"]
            provider = target.get("provider")
            row = next((row for row in rows if row["id"] == session_id
                        and (provider is None or row["provider"] == provider)), None)
            if not row or not UUID.fullmatch(row["id"]):
                raise ValueError("해당 세션 기록을 찾을 수 없습니다.")
            ready[address] = (created, row)
        except (OSError, ValueError, RuntimeError, KeyError, subprocess.SubprocessError) as error:
            errors[address] = str(error)

    for target in targets:
        prepare(target)
    if missing:
        try:
            collect({address: target["pane"] for address, target in missing.items() if target["pane"]},
                    targets=list(missing))
            for target in missing.values():
                prepare(target, retry=False)
        except (OSError, ValueError, sqlite3.Error, subprocess.SubprocessError) as error:
            errors.update(dict.fromkeys(missing, str(error)))
    skipped = len({target["terminal"] for target in targets} - ready.keys() - errors.keys())

    if not ready:
        return {"pasted": 0, "skipped": skipped, "errors": errors}

    connection = Conn()
    try:
        def send(item):
            address, (created, row) = item
            session_id = row["id"]
            try:
                if resume or missing:
                    current = get_terminal(address)
                    if current["created_ms"] != created or current["state"] != "live":
                        raise ValueError("터미널이 변경됐습니다. 메뉴를 다시 여세요.")
                if resume:
                    if not empty_shell(address, current):
                        return address, None, False
                    command = RESUME_COMMANDS[row["provider"]]
                    text = f"\x1b[200~{command} {session_id}\x1b[201~"
                    items = [{"text": text}, {"key": "enter", "mods": 0}]
                else:
                    items = [{"text": session_id}]
                type_into(connection, address, items, time.time() + 25)
                return address, None, True
            except (OSError, ValueError, RuntimeError, KeyError, subprocess.SubprocessError) as error:
                return address, str(error), False

        with ThreadPoolExecutor(max_workers=3 if resume else 8) as pool:
            results = list(pool.map(send, ready.items()))
    finally:
        connection.p.stdin.close()
    errors.update((address, error) for address, error, _ in results if error is not None)
    skipped += sum(error is None and not sent for _, error, sent in results)
    return {"pasted": sum(sent for _, _, sent in results), "skipped": skipped, "errors": errors}


def main():
    action, *args = sys.argv[1:]
    migrate_data(ROOT / "data", DATA)
    if action == "scan":
        return {"recorded": collect(json.loads(args[0]))}
    if action == "list":
        return list_sessions(*args)
    if action == "list-tab":
        return tab_sessions(json.loads(args[0]))
    if action == "paste":
        request = json.loads(args[0])
        return paste(request["targets"], resume=request.get("resume") is True)
    raise ValueError("Invalid session action")


if __name__ == "__main__":
    try:
        print(json.dumps(main()))
    except (OSError, ValueError, RuntimeError, KeyError, sqlite3.Error, subprocess.SubprocessError) as error:
        print(json.dumps({"error": str(error)}))
        sys.exit(1)
