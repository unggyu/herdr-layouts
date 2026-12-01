"""Find the Linux working directory of a Codex process in this Windows pane."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys


def windows_ancestors(interop, powershell):
    script = """
$parents = @{}
Get-CimInstance Win32_Process | ForEach-Object {
    $parents[[int]$_.ProcessId] = [int]$_.ParentProcessId
}
$current = $PID
$ids = @(for ($i = 0; $i -lt 16 -and $current; $i++) {
    $current
    $current = $parents[$current]
})
ConvertTo-Json -InputObject $ids -Compress
"""
    try:
        result = subprocess.run(
            [powershell,
             "-NoProfile", "-NonInteractive", "-Command", script],
            env={**os.environ, "WSL_INTEROP": interop},
            capture_output=True, text=True, timeout=12, check=True,
        )
        return json.loads(result.stdout)
    except (subprocess.SubprocessError, OSError, ValueError):
        return []


def pane_cwd(root_pid, powershell):
    candidates = {}
    for process in Path("/proc").iterdir():
        if not process.name.isdecimal():
            continue
        try:
            argv = (process / "cmdline").read_bytes().split(b"\0")
            if argv[0].rsplit(b"/", 1)[-1] != b"codex":
                continue
            if any(arg in (b"app-server", b"exec", b"review", b"exec-server") for arg in argv[1:3]):
                continue
            if not os.readlink(process / "fd/0").startswith("/dev/pts/"):
                continue
            interop = next(
                (os.fsdecode(var.partition(b"=")[2])
                 for var in (process / "environ").read_bytes().split(b"\0")
                 if var.startswith(b"WSL_INTEROP=")),
                "",
            )
            if interop and Path(interop).is_socket():
                candidates.setdefault(interop, set()).add(os.readlink(process / "cwd"))
        except OSError:
            continue
    with ThreadPoolExecutor(max_workers=6) as pool:
        ancestors = pool.map(lambda interop: windows_ancestors(interop, powershell), candidates)
        paths = {
            cwd
            for interop, ids in zip(candidates, ancestors)
            if root_pid in ids
            for cwd in candidates[interop]
        }
    return paths.pop() if len(paths) == 1 else None


if __name__ == "__main__":
    print(json.dumps(pane_cwd(int(sys.argv[1]), sys.argv[2])))
