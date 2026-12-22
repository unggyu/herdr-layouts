import { div } from "gpui-kit";
import { panes, props, setShared, settings, shared, spaces, theme } from "herdr";
import Pane from "./pane.js";

const PANE_DRAG = "pane-drag.source";

function clearPaneDrag(pane) {
  if (shared(PANE_DRAG)?.pane === pane) setShared(PANE_DRAG, null);
}

export default class DraggablePane extends Pane {
  button(t, id, icon, command, args) {
    return super.button(t, id, icon, command, args)
      .on_mouse_down("left", (_e, cx) => {
        clearPaneDrag(args.pane);
        cx.stop_propagation();
      });
  }

  render(cx) {
    const header = super.render(cx);
    const pane = panes().find((p) => p.pane === props()?.pane);
    const allSpaces = spaces();
    const space = allSpaces.find((s) => s.active);
    const tab = space?.tabs.find((t) => t.id === pane?.tab && t.active);
    if (!pane || !tab || pane.zoomed || (tab.panes > 1 && pane.movable === false)) {
      return header;
    }
    if (space.tabs.length < 2 && !allSpaces.some((s) => s.id !== space.id && s.machine === space.machine)) {
      return header;
    }
    const startDrag = (e, grip = false) => {
      setShared(PANE_DRAG, { pane: pane.pane, tab: pane.tab, start: e.position, grip, pressedAt: Date.now() });
    };
    return header
      .when(tab.panes === 1, el => el.child(
        div().id(`pane-drag-${pane.pane}`).size(22).flex_none().flex().items_center().justify_center()
          .rounded(4).text_color(theme().dim).hover(s => s.bg(theme().hover).text_color(theme().foreground))
          .cursor_grab().tooltip("Drag pane to a tab or space").child("⠿")
          .on_mouse_down("left", (e, cx) => {
            cx.stop_propagation();
            if (e.click_count === 1) startDrag(e);
          }),
      ))
      .on_mouse_down("left", (e) => {
        if (e.click_count === 1) startDrag(e);
      })
      .on_mouse_up("left", () => clearPaneDrag(pane.pane))
      .when(pane.movable, (el) => el.relative().child(
        // The built-in grip owns the press, so observe it in capture before
        // Herdr stops it. This zero-size anchor shares the grip's center.
        div().absolute().left("50%").top("50%").size(0).on_mouse_down_out((e) => {
          if (e.button !== "left" || e.click_count !== 1 || !e.bounds) return;
          const zoom = settings().zoom;
          // Herdr's native pane grip is 28 by 18 logical pixels at zoom 1.
          if (Math.abs(e.position.x - e.bounds.x) <= 14 * zoom
            && Math.abs(e.position.y - e.bounds.y) <= 9 * zoom) startDrag(e, true);
        }),
      ));
  }
}
