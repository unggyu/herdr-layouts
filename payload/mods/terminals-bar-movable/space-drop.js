import { appHome, exec, machines, notify, panes, settings, setShared, shared, spaces } from "herdr";

export const TAB_DRAG = "tab-drag.source";
const PANE_DRAG = "pane-drag.source";

export function startTabDrag(e, space, tab) {
  if (e.click_count === 1) {
    setShared(TAB_DRAG, { tab, space, start: e.position, pressedAt: Date.now() });
  }
}

export function clearTabDrag() {
  if (shared(TAB_DRAG)) setShared(TAB_DRAG, null);
}

export function finishTabDrag(cx) {
  const drag = shared(TAB_DRAG);
  if (!drag) return;
  cx.timer.after(0, () => {
    if (shared(TAB_DRAG)?.pressedAt === drag.pressedAt) clearTabDrag();
  });
}

function getDrop(destination) {
  const drag = shared(PANE_DRAG) ?? shared(TAB_DRAG);
  if (!drag) return null;

  const source = spaces().find(s => s.tabs.some(t => t.id === drag.tab));
  if (!source || source.id === destination.id || source.machine !== destination.machine) return null;
  if (drag.space && drag.space !== source.id) return null;
  if (!machines().some(m => m.name === source.machine && m.layout === "ready")) return null;

  if (drag.pane) {
    const pane = panes().find(p => p.pane === drag.pane && p.tab === drag.tab);
    const tab = source.tabs.find(t => t.id === drag.tab);
    if (!pane || pane.zoomed || (tab.panes > 1 && !pane.movable)) return null;
  }
  return { drag, source };
}

async function moveToSpace(drag, source, destination) {
  const wsl = settings()?.wsl;
  const hostHome = appHome();
  const home = wsl ? hostHome.replaceAll("\\", "/").replace(/^([a-z]):/i, (_, drive) => "/mnt/" + drive.toLowerCase()) : hostHome;
  const request = {
    space: source.id, source: drag.tab, machine: source.machine,
    destinationSpace: destination.id, pane: drag.pane,
  };
  try {
    const result = await exec(wsl ? "/usr/bin/python3" : "__HERDR_PYTHON__", [
      "-I", `${home}/mods/wsl-clipboard/move_pane.py`, JSON.stringify(request),
    ], { timeout: 12000 });
    if (result.code !== 0) throw new Error(result.stderr.trim() || "The layout update failed.");
  } catch (error) {
    notify({ title: "Couldn't move to space", body: String(error.message ?? error), level: "error" });
  }
}

export function bindSpaceDrop(row, destination, theme) {
  return row.when(Boolean(getDrop(destination)), el => el.hover(s => s.bg(theme.selected).text_color(theme.accent)))
    .on_window_mouse_up("left", (e, cx) => {
      const bounds = e.bounds;
      const { x, y } = e.position;
      if (!bounds || x < bounds.x || x >= bounds.x + bounds.width
        || y < bounds.y || y >= bounds.y + bounds.height) return;
      const drop = getDrop(destination);
      if (!drop) return;
      const { drag, source } = drop;
      if (Math.max(Math.abs(x - drag.start.x), Math.abs(y - drag.start.y)) < 4) return;
      const key = drag.pane ? PANE_DRAG : TAB_DRAG;

      // The native grip handles its own release first. The shared gesture can
      // be cleared by its regular release handler when it was cancelled.
      const submit = (cx) => {
        if (shared(key)?.pressedAt !== drag.pressedAt) return;
        setShared(key, null);
        cx.spawn(() => moveToSpace(drag, source, destination));
      };
      if (drag.grip) cx.timer.after(0, submit);
      else submit(cx);
    });
}
