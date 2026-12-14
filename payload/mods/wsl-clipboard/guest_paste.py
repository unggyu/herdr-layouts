"""Copy a Windows clipboard image into a local WSL Codex draft."""
import base64
import json
from pathlib import Path
import re
import subprocess
import sys
import time
import uuid

sys.path.insert(0, str(Path(__file__).parent))
from terminal_input import Conn, type_into

POWERSHELL = "__WINDOWS_ROOT__/System32/WindowsPowerShell/v1.0/powershell.exe"
CAPTURE = Path(__file__).with_name("capture.ps1")


def translate(path, flag):
    return subprocess.check_output(["wslpath", flag, str(path)], text=True, timeout=3).strip()


def windows_call(*args, timeout):
    process = subprocess.run(
        [translate(POWERSHELL, "-u"), "-NoProfile", "-NonInteractive", "-STA", *args],
        stdin=subprocess.DEVNULL, capture_output=True, check=True, timeout=timeout,
    )
    return process.stdout


def start_broker():
    script = translate(CAPTURE.with_name("clipboard-broker.ps1"), "-w")
    quoted_path = "'" + chr(34) + script.replace("'", "''") + chr(34) + "'"
    statement = (
        f"Start-Process -FilePath '{POWERSHELL}' -WindowStyle Hidden "
        "-ArgumentList @('-NoProfile','-NonInteractive','-STA','-ExecutionPolicy','Bypass',"
        f"'-File',{quoted_path})"
    )
    encoded = base64.b64encode(statement.encode("utf-16-le")).decode("ascii")
    windows_call("-EncodedCommand", encoded, timeout=5)


def capture_through_broker():
    inbox = CAPTURE.parent / "clipboard-requests"
    heartbeat = inbox / "worker.alive"
    try:
        fresh = time.time() - heartbeat.stat().st_mtime < 6
    except FileNotFoundError:
        fresh = False
    if not fresh:
        try:
            start_broker()
        except (OSError, subprocess.SubprocessError):
            return None
    inbox.mkdir(exist_ok=True)
    nonce = uuid.uuid4().hex
    request = inbox / f"{nonce}.request"
    reply = inbox / f"{nonce}.json"
    request.touch(exist_ok=False)
    try:
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            if reply.is_file():
                result = json.loads(reply.read_text(encoding="utf-8-sig"))
                if result.get("error"):
                    raise RuntimeError(result["error"])
                return result
            time.sleep(0.05)
    finally:
        request.unlink(missing_ok=True)
        reply.unlink(missing_ok=True)
    return None


def capture():
    if result := capture_through_broker():
        return result
    script = translate(CAPTURE, "-w")
    response = windows_call("-ExecutionPolicy", "Bypass", "-File", script, timeout=5)
    return json.loads(response.decode("utf-8-sig"))


def main(terminal):
    if not re.fullmatch(r"t[0-9a-z]+", terminal):
        raise ValueError("Invalid local terminal")
    result = capture()
    if result["kind"] != "image":
        return result
    path = translate(result["windowsPath"], "-u")
    if not Path(path).is_file():
        raise RuntimeError("Clipboard image file is unavailable in WSL")
    connection = Conn()
    try:
        type_into(connection, terminal, [{"text": "\x1b[200~" + path + "\x1b[201~"}], time.time() + 8)
    finally:
        connection.p.stdin.close()
    return {"kind": "image", "wsl": True}


if __name__ == "__main__":
    try:
        print(json.dumps(main(sys.argv[1])))
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        print(json.dumps({"error": str(error)}))
        sys.exit(1)
