import { appHome, exec, settings, machines, notify, panes, run } from "herdr";

const STORAGE_KEY = "pane-grid-tabs";
const EDIT_DELAY = 150;
const MAX_RETRIES = 6;

function readGridTabs() {
  try {
    const ids = JSON.parse(localStorage.getItem(STORAGE_KEY) ?? "[]");
    return new Set(Array.isArray(ids) ? ids : []);
  } catch {
    return new Set();
  }
}

export default class PaneGrid {
  constructor() {
    this.enabled = readGridTabs();
    this.tabs = new Map();
  }

  toggle(space, cx) {
    const tab = space?.tabs.find((tab) => tab.active);
    if (!tab) return;
    const enabled = !this.enabled.has(tab.id);
    if (enabled) {
      this.enabled.add(tab.id);
      const zoomed = panes().find((pane) => pane.tab === tab.id && pane.zoomed);
      if (zoomed) run("pane.zoom", { pane: zoomed.pane });
    } else {
      this.enabled.delete(tab.id);
      this.tabs.get(tab.id)?.timer?.cancel();
      this.tabs.delete(tab.id);
    }
    localStorage.setItem(STORAGE_KEY, JSON.stringify([...this.enabled]));
    notify({ title: enabled ? "패인 그리드 켜짐" : "패인 그리드 꺼짐" });
    cx.notify();
  }

  observe(space, cx) {
    const tab = space?.tabs.find((tab) => tab.active);
    if (!tab || !this.enabled.has(tab.id)) return;
    const ids = panes().filter((pane) => pane.tab === tab.id).map((pane) => pane.pane);
    if (!ids.length) return;

    let state = this.tabs.get(tab.id);
    if (!state) {
      state = { seen: new Set() };
      this.tabs.set(tab.id, state);
    }
    const added = ids.filter((id) => !state.seen.has(id));
    if (added.length || ids.length !== state.seen.size) {
      const append = state.seen.size ? [...(state.pending?.append ?? []), ...added] : [];
      state.seen = new Set(ids);
      state.pending = {
        machine: space.machine, space: space.id, tab: tab.id, panes: ids,
        append: [...new Set(append)].filter((id) => state.seen.has(id)),
      };
      state.retries = 0;
      state.timer?.cancel();
      state.timer = null;
    }
    this.schedule(state, cx);
  }

  schedule(state, cx, delay = EDIT_DELAY) {
    const pending = state.pending;
    if (!pending || state.timer || state.running || this.tabs.get(pending.tab) !== state) return;
    if (!machines().some((machine) => machine.name === pending.machine && machine.layout === "ready")) return;
    state.timer = cx.timer.after(delay, (cx) => {
      state.timer = null;
      cx.spawn((cx) => this.apply(state, cx));
    });
  }

  async apply(state, cx) {
    const pending = state.pending;
    if (!pending || this.tabs.get(pending.tab) !== state) return;
    state.running = true;
    let delay = EDIT_DELAY;
    try {
      const home = settings()?.wsl ? appHome().replaceAll("\\", "/").replace(/^([a-z]):/i, (_, drive) => "/mnt/" + drive.toLowerCase()) : appHome();
      const result = await exec(settings()?.wsl ? "/usr/bin/python3" : "__HERDR_PYTHON__", [
        "-I", `${home}/mods/wsl-clipboard/pane_grid.py`, JSON.stringify(pending),
      ], { timeout: 12000 });
      if (this.tabs.get(pending.tab) !== state || state.pending !== pending) return;
      if (result.code !== 0) throw new Error(result.stderr.trim() || "레이아웃을 저장할 수 없습니다.");
      const status = result.stdout.trim();
      if (status === "retry") {
        if (++state.retries > MAX_RETRIES) throw new Error("패인 변경을 저장한 뒤 다시 정렬해 주세요.");
        delay = Math.min(EDIT_DELAY * 2 ** state.retries, 1000);
      } else if (status === "ok") {
        state.pending = null;
      } else {
        throw new Error("정렬 결과를 읽을 수 없습니다.");
      }
    } catch (error) {
      if (this.tabs.get(pending.tab) === state && state.pending === pending) {
        state.pending = null;
        notify({ title: "패인 그리드 정렬 실패", body: String(error.message ?? error), level: "error" });
      }
    } finally {
      state.running = false;
      this.schedule(state, cx, delay);
    }
  }
}
