import { div } from "gpui-kit";
import { setShared, settings, shared, spaces } from "herdr";

const PANE_DRAG = "pane-drag.source";

export function clearPaneHeaderDrag(pane) {
  if (shared(PANE_DRAG)?.pane === pane) setShared(PANE_DRAG, null);
}

export function withPaneDrag(header, pane) {
  const space = spaces().find((s) => s.active);
  const tab = space?.tabs.find((t) => t.id === pane?.tab && t.active);
  if (!pane || !tab || space.tabs.length < 2 || pane.zoomed || (tab.panes > 1 && pane.movable === false)) {
    return header;
  }

  const start = (e, grip = false) => {
    setShared(PANE_DRAG, { pane: pane.pane, tab: pane.tab, start: e.position, grip, pressedAt: Date.now() });
  };
  return header
    .on_mouse_down("left", (e) => {
      if (e.click_count === 1) start(e);
    })
    .on_mouse_up("left", () => clearPaneHeaderDrag(pane.pane))
    .when(pane.movable, (el) => el.relative().child(
      // This zero-size anchor observes presses in Herdr's native 28 × 18 px grip.
      div().absolute().left("50%").top("50%").size(0).on_mouse_down_out((e) => {
        if (e.button !== "left" || e.click_count !== 1 || !e.bounds) return;
        const zoom = settings()?.zoom ?? 1;
        if (Math.abs(e.position.x - e.bounds.x) <= 14 * zoom
          && Math.abs(e.position.y - e.bounds.y) <= 9 * zoom) start(e, true);
      }),
    ));
}
