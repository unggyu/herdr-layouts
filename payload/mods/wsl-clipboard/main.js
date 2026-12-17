import { View, div } from "gpui-kit";
import { nextCommand, focused, exec, appHome, run, notify, checking, window, panes, settings, shared, setShared } from "herdr";
const CODEX_SCAN_INTERVAL = 30000;
const CODEX_SCAN_STARTED = "wsl-clipboard.codex-scan-started";

function focusedTerminal() {
  const focus = focused();
  return focus?.shown ?? focus?.terminal;
}

export default class WslClipboard extends View {
  init(_props, cx) {
    this.busy = false;
    if (!checking()) {
      cx.timer.after(500, cx => this.scanCodexSessions(cx));
      cx.timer.every(5000, cx => this.scanCodexSessions(cx));
    }
    cx.spawn(async (cx) => {
      for (;;) {
        const command = await nextCommand();
        if (command.startsWith("paste-codex:")) {
          try {
            const request = JSON.parse(command.slice("paste-codex:".length));
            if (request.batch) {
              // The desktop layout owns tab membership. Core labels can lag after pane moves.
              request.targets = panes()
                .filter(pane => (request.scope === "all" || pane.tab === request.tab) && /^t[0-9a-z]+$/.test(pane.terminal ?? ""))
                .map(({pane, terminal}) => ({pane, terminal}));
            }
            const result = await this.codexSessions("paste", [JSON.stringify(request)], 120000);
            const data = JSON.parse(result.stdout);
            if (result.code !== 0 || data.error) throw new Error(data.error || result.stderr);
            const failed = Object.keys(data.errors).length;
            if (request.batch || data.skipped || failed) {
              const counts = [`${data.pasted}개 ${request.resume ? "복원 시작" : "붙여넣음"}`];
              if (data.skipped) counts.push(`${request.resume ? "기록 없음 또는 사용 중" : "기록 없음"} ${data.skipped}개`);
              if (failed) counts.push(`입력 실패 ${failed}개`);
              notify({title: request.resume ? "Codex 세션 복원 요청" : "Codex 세션 ID 붙여넣기", body: counts.join(" · "), level: failed ? "error" : "info"});
            }
          } catch (error) {
            notify({title: "Codex 세션 ID 붙여넣기 실패", body: String(error?.message ?? error), level: "error"});
          }
          continue;
        }
        if (command.startsWith("copy-id:")) {
          const terminal = command.slice(8);
          try {
            const r = await exec("__WINDOWS_ROOT__/System32/WindowsPowerShell/v1.0/powershell.exe", ["-NoProfile", "-NonInteractive", "-Command", "Set-Clipboard -Value '" + terminal.replace(/'/g, "''") + "'"]);
            if (r.code !== 0) throw new Error(r.stderr || r.stdout || "Clipboard copy failed");
            notify({title: "터미널 ID 복사", body: terminal});
          } catch (error) {
            notify({title: "터미널 ID 복사 실패", body: String(error?.message ?? error), level: "error"});
          }
          continue;
        }
        const reveal = command === "reveal" || command.startsWith("reveal:");
        const open = command === "open" || command.startsWith("open:");
        const fileAction = reveal || open;
        if ((!fileAction && command !== "paste") || this.busy) continue;
        const target = command.startsWith("reveal:") ? command.slice(7) : command.startsWith("open:") ? command.slice(5) : focusedTerminal();
        if (!target) continue;
        this.busy = true;
        try {
          if (fileAction) {
            run("pane.focus", { terminal: target });
            run("terminal.copy");
          }
          const script = fileAction ? "open_path.py" : "paste.py";
          const actionArgs = open ? ["--action", "open"] : [];
          const r = await exec("__HERDR_PYTHON__", ["-I", `${appHome()}/mods/wsl-clipboard/${script}`, target, ...actionArgs], fileAction ? {timeout: 30000} : undefined);
          let result;
          try { result = JSON.parse(r.stdout); } catch { throw new Error(r.stderr || r.stdout || "Clipboard bridge failed"); }
          if (r.code !== 0 || result.error) throw new Error(result.error || r.stderr);
          if (result.kind === "text" && focusedTerminal() === target) run("terminal.paste");
        } catch (error) {
          notify({title:fileAction ? "파일 열기" : "Image paste failed", body:String(error?.message ?? error), level:"error"});
        } finally { this.busy = false; }
        cx.notify();
      }
    });
  }

  guestHome() {
    return appHome().replaceAll("\\", "/").replace(/^([a-z]):/i, (_, drive) => "/mnt/" + drive.toLowerCase());
  }

  codexSessions(action, args = [], timeout = 30000) {
    const home = settings()?.wsl ? this.guestHome() : appHome();
    return exec(settings()?.wsl ? "/usr/bin/python3" : "__HERDR_PYTHON__", [
      "-I", `${home}/mods/menu-files/codex_sessions.py`, action, ...args,
    ], {timeout});
  }

  scanCodexSessions(cx) {
    if (window()?.platform !== "windows") return;
    const now = Date.now();
    const last = shared(CODEX_SCAN_STARTED);
    if (typeof last === "number" && last <= now && now - last < CODEX_SCAN_INTERVAL) return;
    const bindings = Object.fromEntries(panes().filter(p => /^t[0-9a-z]+$/.test(p.terminal ?? ""))
      .map(p => [p.terminal, p.pane]));
    if (Object.keys(bindings).length === 0) return;
    // Persist across view recreation and share between windows in this app home.
    setShared(CODEX_SCAN_STARTED, now);
    cx.spawn(async () => {
      try {
        const result = await this.codexSessions("scan", [JSON.stringify(bindings)], 120000);
        if (result.code !== 0) throw new Error(result.stdout || result.stderr);
        if (result.stderr.trim()) console.warn(result.stderr.trim());
      } catch (error) {
        console.error("Codex 세션 ID 수집 실패", String(error));
      }
    });
  }

  render() { return div(); }
}
