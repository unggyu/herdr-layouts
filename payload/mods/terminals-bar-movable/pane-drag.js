import { appHome, exec, settings, machines, notify, panes, run, setShared, shared, spaces } from "herdr";

export const PANE_DRAG = "pane-drag.source";

export function canMovePane(pane) {
  if (!pane || pane.zoomed) return false;
  const space = spaces().find((s) => s.active);
  return space?.tabs.length > 1 && space.tabs.some((tab) => tab.id === pane.tab && tab.active
    && (tab.panes === 1 || pane.movable !== false))
    && machines().some((machine) => machine.name === space.machine && machine.layout === "ready");
}

export function passedThreshold(drag, at) {
  return Math.max(Math.abs(at.x - drag.start.x), Math.abs(at.y - drag.start.y)) >= 4;
}

export async function movePane(drag, space, tab, target, cx) {
  const payload = {
    pane: drag.pane, source: drag.tab, space: space.id, machine: space.machine,
    destination: tab.id, beside: target?.pane,
  };
  try {
    const home = settings()?.wsl ? appHome().replaceAll("\\", "/").replace(/^([a-z]):/i, (_, drive) => "/mnt/" + drive.toLowerCase()) : appHome();
    const result = await exec(settings()?.wsl ? "/usr/bin/python3" : "__HERDR_PYTHON__", [
      "-I", `${home}/mods/wsl-clipboard/move_pane.py`, JSON.stringify(payload),
    ], { timeout: 12000 });
    if (result.code !== 0) throw new Error(result.stderr.trim() || "The layout update failed.");
  } catch (error) {
    notify({ title: "Couldn't move pane", body: error.message, level: "error" });
    return;
  }

  // The core publishes the updated layout asynchronously. Wait until Herdr
  // sees the new location before selecting the pane.
  const focusWhenMoved = (cx, retries) => {
    const currentPanes = panes();
    if (currentPanes.some((pane) => pane.pane === drag.pane && pane.tab === tab.id)) {
      const currentSpace = spaces().find((s) => s.active && s.id === space.id);
      const source = currentSpace?.tabs.find((t) => t.id === drag.tab);
      if (currentSpace && (!source || source.active)) {
        const zoomed = currentPanes.find((pane) => pane.tab === tab.id && pane.zoomed);
        if (zoomed) run("pane.zoom", { pane: zoomed.pane });
        run("pane.focus", { pane: drag.pane });
      }
    } else if (retries > 0) {
      cx.timer.after(100, (cx) => focusWhenMoved(cx, retries - 1));
    }
  };
  focusWhenMoved(cx, 30);
}

function contains(bounds, { x, y }) {
  return bounds && x >= bounds.x && x < bounds.x + bounds.width
    && y >= bounds.y && y < bounds.y + bounds.height;
}

export class PaneDrop {
  clear() {
    if (shared(PANE_DRAG)) setShared(PANE_DRAG, null);
  }

  outsidePress(e) {
    const drag = shared(PANE_DRAG);
    // In a bottom taskbar the pane's capture handler can record this press
    // before the bar's outside handler sees it.
    if (drag?.grip && e.button === "left"
      && drag.start.x === e.position.x && drag.start.y === e.position.y) return;
    this.clear();
  }

  rememberGripTarget(e, tab, target) {
    const drag = shared(PANE_DRAG);
    if (drag?.grip && contains(e.bounds, e.position)) {
      this.gripDrop = { pressedAt: drag.pressedAt, tab, target };
    }
  }

  releaseGrip(e, cx) {
    const drag = shared(PANE_DRAG);
    if (!drag?.grip || !contains(e.bounds, e.position)) return;
    cx.timer.after(0, (cx) => {
      const drop = this.gripDrop;
      if (drop?.pressedAt === drag.pressedAt) this.gripDrop = null;
      // A release that reaches regular tab handlers cancels a provisional
      // grip drag. The native pane grip consumes its own release.
      if (shared(PANE_DRAG)?.pressedAt !== drag.pressedAt) return;
      this.clear();
      if (drop?.pressedAt === drag.pressedAt && contains(e.bounds, e.position)) {
        this.submit(drag, drop.tab, drop.target, e.position, cx);
      }
    });
  }

  releaseTab(e, tab, target, cx) {
    const drag = shared(PANE_DRAG);
    if (!drag) return false;
    this.clear();
    if (!drag.grip) this.submit(drag, tab, target, e.position, cx);
    return true;
  }

  submit(drag, tabId, target, position, cx) {
    const space = spaces().find((s) => s.active);
    const tab = space?.tabs.find((t) => t.id === tabId);
    if (this.moving || !tab || drag.tab === tabId || !passedThreshold(drag, position)
      || !canMovePane(panes().find((p) => p.pane === drag.pane && p.tab === drag.tab))) return;

    this.moving = true;
    cx.spawn(async (cx) => {
      try {
        await movePane(drag, space, tab, target, cx);
      } finally {
        this.moving = false;
        cx.notify();
      }
    });
  }
}
