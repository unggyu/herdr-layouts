"""Read-only WSL process/session inventory. No chat content is returned or saved."""
import concurrent.futures
from contextlib import closing
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys

UUID = re.compile(r"^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$")


def processes(*, include_protected=False):
    result = []
    for path in Path("/proc").iterdir():
        if not path.name.isdigit():
            continue
        try:
            argv = [s.decode() for s in (path / "cmdline").read_bytes().split(b"\0") if s]
            if not argv:
                continue
            provider = Path(argv[0]).name.removesuffix(".exe")
            if provider == "node" and len(argv) > 1 and Path(argv[1]).name in {"claude", "cli.js"}:
                if Path(argv[1]).name == "claude" or "@anthropic-ai/claude-code" in argv[1]:
                    provider = "claude"
            if provider not in {"codex", "claude"}:
                continue
            if provider == "codex" and any(s in argv[1:3] for s in ("app-server", "exec", "review", "exec-server")):
                continue
            stat = (path / "stat").read_text().rsplit(")", 1)[1].split()
            if not int(stat[4]) or (provider == "claude" and stat[2] != stat[5]):
                continue
            proc = {"pid": int(path.name), "start": stat[19], "argv": argv,
                    "tty": stat[4], "group": stat[2], "provider": provider}
            try:
                if not os.readlink(path / "fd/0").startswith("/dev/pts/"):
                    continue
                env = dict(s.split("=", 1) for s in (path / "environ").read_bytes().decode().split("\0") if "=" in s)
                proc.update(cwd=os.readlink(path / "cwd"), env=env)
            except PermissionError:
                if not include_protected or path.stat().st_uid != os.getuid():
                    continue
                proc["protected"] = True
            result.append(proc)
        except (OSError, UnicodeError, ValueError, IndexError):
            continue
    return result


def claude_home(env):
    return Path(env.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def resolve_claude(proc):
    # Claude Code writes a live registry entry keyed by its PID, including
    # after /resume switches the session inside an existing process.
    home = claude_home(proc["env"])
    try:
        metadata = json.loads((home / "sessions" / f"{proc['pid']}.json").read_text(encoding="utf-8"))
        session_id = metadata["sessionId"]
        if (metadata["pid"] == proc["pid"] and metadata.get("kind") == "interactive"
                and str(metadata.get("procStart", proc["start"])) == proc["start"]
                and isinstance(session_id, str) and UUID.fullmatch(session_id)):
            title = metadata.get("name")
            return {"id": session_id, "title": title if isinstance(title, str) else None, "name": None}
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def windows_ancestors(proc):
    # Selecting this WSL interop instance makes the Windows child a descendant
    # of the *same pane's* wsl.exe. No folder/title guessing is used for pane IDs.
    script = r"""$all=@(Get-CimInstance Win32_Process | Select-Object ProcessId,ParentProcessId);
$current=$PID;$ids=@();for($i=0;$i -lt 14;$i++){
$row=$all | Where-Object ProcessId -eq $current | Select-Object -First 1;
if(-not $row){break};$ids += [int]$row.ProcessId;$current=$row.ParentProcessId};
ConvertTo-Json -Compress -InputObject @($ids)"""
    r = subprocess.run(["/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe",
                        "-NoProfile", "-NonInteractive", "-Command", script],
                       env=proc["env"], capture_output=True, text=True, timeout=18)
    return json.loads(r.stdout) if r.returncode == 0 else []


def clean_title(value):
    return re.sub(r"^[^\w]+", "", value, flags=re.UNICODE).rsplit(" | ", 1)[0].strip()


def strings(value):
    if isinstance(value, dict):
        for key, item in value.items():
            if key == "text" and isinstance(item, str):
                yield item
            elif isinstance(item, (list, dict)):
                yield from strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from strings(item)


def disambiguate(home, candidates, screen):
    """Require a unique 48-character transcript match; never choose 'latest'."""
    screen = re.sub(r"\s+", "", re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", screen))
    if len(screen) < 48:
        return None
    matches = []
    try:
        db = sqlite3.connect(f"file:{home}/thread_history_1.sqlite?mode=ro", uri=True, timeout=2)
        for row in candidates:
            found = False
            for (item,) in db.execute("select item_json from thread_items where thread_id=? "
                                     "and item_type in ('userMessage','agentMessage') "
                                     "order by rollout_ordinal desc limit 50", (row["id"],)):
                for text in strings(json.loads(item)):
                    text = re.sub(r"\s+", "", text)
                    if any(text[i:i + 48] in screen for i in range(0, max(0, len(text) - 47), 12)):
                        found = True
                        break
                if found:
                    break
            if found:
                matches.append(row)
        db.close()
    except (sqlite3.Error, ValueError):
        return None
    return matches[0] if len(matches) == 1 else None


def load_threads(home):
    try:
        with closing(sqlite3.connect(f"file:{home}/state_5.sqlite?mode=ro", uri=True, timeout=2)) as db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute(
                "SELECT id, title, name, cwd FROM threads WHERE archived=0 AND source IN ('cli','vscode')")]
    except sqlite3.Error:
        return None


def resolve(proc, terminal, *, rows=None):
    home = proc["env"].get("CODEX_HOME", str(Path.home() / ".codex"))
    if rows is None:
        rows = load_threads(home)
    if rows is None:
        return None, "Codex session database unavailable"
    explicit = next((a for a in proc["argv"][1:] if UUID.fullmatch(a)), None)
    title = clean_title(terminal.get("title", ""))
    screen = terminal.get("screen_text", "")
    status = re.search(r"\bSession:\s*([0-9a-f-]{36})", screen)
    if status:
        row = next((r for r in rows if r['id'] == status[1] and r['cwd'] == proc['cwd']
                    and (not title or title in (r['title'], r['name'], Path(proc['cwd']).name))), None)
        if row:
            return row, 'status-session-id'
    candidates = [r for r in rows if r["cwd"] == proc["cwd"] and
                  (r["id"] == explicit if explicit else title and title in (r["title"], r["name"]))]
    if len(candidates) == 1:
        return candidates[0], "explicit-id" if explicit else "unique-title-and-folder"
    if len(candidates) > 1:
        match = disambiguate(home, candidates, terminal.get("screen_text", ""))
        if match:
            return match, "title-folder-and-transcript"
        return None, "ambiguous-session"
    if "Resume a previous session" in screen or "Resume a previous chat" in screen:
        return None, "resume-picker"
    match = disambiguate(home, [r for r in rows if r['cwd'] == proc['cwd']], screen)
    if match:
        return match, 'folder-and-transcript'
    if (title == Path(proc['cwd']).name and 'OpenAI Codex' in screen
            and not re.search(r'^\s*›\s+(?!Ask Codex|$)\S', screen, re.M)
            and not re.search(r'^\s*•\s', screen, re.M)):
        return None, 'fresh-cli'
    return None, "unidentified-session"


def find_titles(homes, missing):
    titles = {}
    if not missing:
        return titles
    for home in homes:
        try:
            with sqlite3.connect(f"file:{home}/state_5.sqlite?mode=ro", uri=True, timeout=2) as db:
                for session_id, name, title in db.execute("SELECT id, name, title FROM threads"):
                    if session_id in missing and (name or title):
                        titles[session_id] = name or title
        except sqlite3.Error:
            continue
    return titles


def inventory(request):
    kernel_boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    init_start = Path('/proc/1/stat').read_text().rsplit(')', 1)[1].split()[19]
    # WSL distributions can restart while a sibling keeps the shared kernel up.
    boot = kernel_boot + ':' + init_start
    roots = {int(t["pid"]): t for t in request.get("terminals", []) if t.get("pid")}
    cache = request.get("process_cache", {}) if request.get("boot_id") == boot else {}
    procs = processes() if roots else []
    mapped = []
    def map_one(proc):
        key = f"{proc['pid']}:{proc['start']}"
        saved = cache.get(key)
        if saved and saved.get("root_pid") in roots:
            return proc, key, saved
        try:
            ancestors = windows_ancestors(proc)
        except (subprocess.SubprocessError, ValueError, OSError):
            ancestors = []
        root = next((pid for pid in ancestors if pid in roots), None)
        return proc, key, {"root_pid": root}
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        for proc, key, saved in pool.map(map_one, procs):
            if not saved["root_pid"]:
                continue
            cache[key] = saved
            terminal = roots[saved["root_pid"]]
            provider = proc["provider"]
            session = resolve_claude(proc) if provider == "claude" else resolve(proc, terminal)[0]
            if session:
                mapped.append({"terminal": terminal["address"], "session_id": session["id"],
                               "provider": provider, "title": session["name"] or session["title"]})
    current = {f"{p['pid']}:{p['start']}" for p in procs}
    default_home = str(Path.home() / ".codex")
    homes = {default_home, os.environ.get("CODEX_HOME", default_home)}
    homes.update(proc["env"].get("CODEX_HOME", default_home) for proc in procs)
    titles = find_titles(homes, set(request.get("missing_titles", [])))
    return {"boot_id": boot, "records": mapped, "titles": titles,
            "process_cache": {k: v for k, v in cache.items() if k in current}}


if __name__ == "__main__":
    print(json.dumps(inventory(json.load(sys.stdin)), ensure_ascii=False))
