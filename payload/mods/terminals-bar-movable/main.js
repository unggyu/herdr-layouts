// Terminals layout's draggable top bar: space picker, tabs, and window controls.

import { View, div, svg, image } from "gpui-kit";
import { h_flex } from "gpui-base";
import { spaces, panes, run, theme, home, openOverlay, window as win, nextCommand, shared } from "herdr";
import { PANE_DRAG, PaneDrop, passedThreshold } from "./pane-drag.js";
import { TAB_DRAG, bindSpaceDrop, clearTabDrag, finishTabDrag, startTabDrag } from "./space-drop.js";
import PaneGrid from "./pane-grid.js";

const C = {
  tray: "#1d1f22",
  // The shown tab stands out; a hovered one only hints, so the two never look alike.
  tab: "#34373c",
  tabEdge: "#4a4d53",
  hover: "#ffffff07",
  edge: "#383b40",
  chip: "#252628",
  text: "#e8e9eb",
  dim: "#8b8f95",
};

function folder(cwd) {
  if (!cwd) return "";
  const h = home();
  return cwd === h ? "~" : cwd.startsWith(h + "/") ? "~" + cwd.slice(h.length) : cwd;
}

// The pane a tab's tab speaks for: the focused one, else its agent, else the first.
function lead(all, id) {
  const mine = all.filter((p) => p.tab === id);
  return mine.find((p) => p.focused) ?? mine.find((p) => p.program?.agent) ?? mine[0];
}

// The program's tile from the app's table: its color, its glyph (or logo) on it.
function tile(t, p) {
  const g = p?.program;
  const dot = p?.status && p.status !== "idle" ? t[p.status] : null;
  return div()
    .relative()
    .flex_none()
    .w(26)
    .h(26)
    .rounded(7)
    .border_1()
    .border_color("#ffffff14")
    .bg(g?.tile ?? C.chip)
    .flex()
    .items_center()
    .justify_center()
    .when(Boolean(g?.icon), (el) =>
      el.child(g.tint ? svg(g.icon).size(15).text_color(g.color ?? C.text) : image(g.icon).w(15).h(15)),
    )
    .when(Boolean(dot), (el) =>
      el.child(div().absolute().top(-4).right(-4).w(11).h(11).rounded_full().border_2().border_color(C.tray).bg(dot)),
    );
}

// A control in the draggable bar: the press is its own, not the window's
// (a right press there would open the system's window menu).
function own(el) {
  return el.on_mouse_down("left", (_e, cx) => cx.stop_propagation()).on_mouse_down("right", (_e, cx) => cx.stop_propagation());
}

function windowButton(id, icon, command) {
  return own(
    div()
      .id(id)
      .flex_none()
      .w(24)
      .h(24)
      .rounded_full()
      .flex()
      .items_center()
      .justify_center()
      .bg(C.chip)
      .text_color(C.dim)
      .cursor_pointer()
      .hover((s) => s.bg(C.edge).text_color(C.text))
      .on_click(() => run(command))
      .child(svg(`mods/terminals-bar-movable/${icon}.svg`).size(14)),
  );
}

function iconButton(id, icon, onClick) {
  return own(div())
    .id(id)
    .flex_none()
    .p(7)
    .rounded(8)
    .text_color(C.dim)
    .cursor_pointer()
    .hover((s) => s.bg(C.chip).text_color(C.text))
    .on_click(onClick)
    .child(svg(`mods/terminals-bar-movable/${icon}.svg`).size(17));
}

export default class TerminalsBar extends View {
  init(_props, cx) {
    this.pressedTab = null;
    this.showSpaceTargets = false;
    this.paneDrop = new PaneDrop();
    this.paneDrop.clear();
    this.grid = new PaneGrid();
    cx.spawn(async (cx) => {
      for (;;) {
        const command = await nextCommand();
        const space = spaces().find((s) => s.active);
        if (command === "toggle-pane-grid") {
          this.grid.toggle(space, cx);
          continue;
        }
        const index = space?.tabs.findIndex((t) => t.active) ?? -1;
        if (index < 0) continue;
        const offset = command === "move-left" ? -1 : command === "move-right" ? 1 : 0;
        const next = index + offset;
        if (offset && next >= 0 && next < space.tabs.length) {
          run("tab.move", { id: space.tabs[index].id, index: next + 1 });
          cx.notify();
        }
      }
    });
  }

  render(cx) {
    const t = theme();
    const space = spaces().find((p) => p.active);
    if (!space) return div();
    this.grid.observe(space, cx);
    const all = panes();
    const w = win() ?? {};

    const tab = (c) => {
      const p = lead(all, c.id);
      const where = folder(p?.cwd);
      return own(h_flex())
        .id(`tm-${c.id}`)
        .flex_shrink(1)
        .w(260)
        .min_w(0)
        .h_full()
        .pl(5)
        .pr(12)
        .gap(9)
        .items_center()
        .rounded(13)
        .border_1()
        .cursor_pointer()
        .text_size(13)
        .when(c.active, (el) => el.bg(C.tab).border_color(C.tabEdge))
        .when(!c.active, (el) => el.border_color("#00000000").hover((s) => s.bg(C.hover)))
        .on_mouse_down("left", (e, cx) => {
          cx.stop_propagation();
          this.paneDrop.clear();
          this.pressedTab = { id: c.id, space: space.id };
          startTabDrag(e, space.id, c.id);
        })
        .on_window_mouse_up("left", (e) => this.paneDrop.rememberGripTarget(e, c.id, p))
        .on_mouse_up("left", (e, cx) => {
          cx.stop_propagation();
          const from = this.pressedTab;
          this.pressedTab = null;
          if (this.paneDrop.releaseTab(e, c.id, p, cx)) return;
          if (!from || from.space !== space.id) return;
          if (from.id !== c.id) {
            run("tab.move", { id: from.id, index: space.tabs.findIndex((t) => t.id === c.id) + 1 });
          } else {
            run("tab.select", { id: c.id });
          }
        })
        .on_mouse_down("right", () =>
          openOverlay({ mod: "menu", kind: "popup", width: 200, props: { tab: "tab", target: { id: c.id, space: space.id } } }),
        )
        .child(tile(t, p))
        .child(
          h_flex()
            .min_w(0)
            .gap(6)
            .truncate()
            .child(div().flex_none().text_color(c.active ? C.text : "#c4c6ca").child(c.name))
            .when(Boolean(where), (el) => el.child(div().truncate().text_color(C.dim).child(where))),
        );
    };

    const destinations = this.showSpaceTargets
      ? spaces().filter(s => s.id !== space.id && s.machine === space.machine)
      : [];

    return h_flex()
      .id("terminals-bar")
      .on_mouse_up("left", () => { this.pressedTab = null; this.paneDrop.clear(); })
      .on_mouse_down_out((e) => {
        this.pressedTab = null;
        this.paneDrop.outsidePress(e);
        clearTabDrag();
      })
      .on_window_mouse_move((e, cx) => {
        const drag = shared(PANE_DRAG) ?? shared(TAB_DRAG);
        const show = Boolean(drag && e.pressed_button === "left" && passedThreshold(drag, e.position));
        if (show !== this.showSpaceTargets) {
          this.showSpaceTargets = show;
          cx.notify();
        }
        if (e.pressed_button !== "left") this.paneDrop.clear();
      })
      .on_window_mouse_up("left", (e, cx) => {
        if (e.bounds && (e.position.y < e.bounds.y || e.position.y >= e.bounds.y + e.bounds.height)) {
          this.pressedTab = null;
        }
        finishTabDrag(cx);
        if (this.showSpaceTargets) {
          this.showSpaceTargets = false;
          cx.notify();
        }
      })
      .size_full()
      .gap(8)
      .items_center()
      // macOS: the window buttons sit here (the layout's traffic_lights).
      .when(w.platform === "macos" && w.titlebar === "none" && !w.fullscreen, (el) => el.pl(72))
      .child(
        own(h_flex())
          .id("tm-space")
          .flex_none()
          .h(30)
          .pl(10)
          .pr(12)
          .gap(8)
          .items_center()
          .rounded_full()
          .bg(C.chip)
          .cursor_pointer()
          .text_size(13)
          .text_color(C.dim)
          .hover((s) => s.text_color(C.text))
          .on_click(() => openOverlay({ mod: "picker", kind: "popup", at: "top", offset: 40, width: 640, height: 0.8 }))
          .child(svg("mods/terminals-bar-movable/stack.svg").size(15))
          .child(div().max_w(160).truncate().text_color(C.text).child(space.name)),
      )
      .child(
        h_flex()
          .id("terminals-tabs")
          .flex_shrink(1)
          .min_w(0)
          .h(36)
          .p(3)
          .gap(3)
          .rounded(16)
          .bg(C.tray)
          .on_window_mouse_up("left", (e, cx) => this.paneDrop.releaseGrip(e, cx))
          .children(space.tabs.map(tab)),
      )
      .child(h_flex().flex_1().h(30).items_center().gap(4)
        .min_w(destinations.length ? 104 : 0).overflow_x_scroll()
        .children(destinations.map(destination => bindSpaceDrop(
          h_flex().id(`tm-drop-${destination.id}`).h_full().flex_none().max_w(144).px(8)
            .items_center().rounded(7).border_1().border_color(t.accent).text_color(t.accent)
            .tooltip(destination.name).child(div().truncate().child(destination.name)),
          destination, t,
        ))))
      .child(iconButton("tm-keys", "command", () => run("app.palette")))
      .child(iconButton("tm-new", "plus", () => run("tab.new", { space: space.id })))
      .when(Boolean(w.buttons), (el) =>
        el.child(
          h_flex()
            .flex_none()
            .pl(6)
            .pr(4)
            .gap(8)
            .child(windowButton("tm-min", "win-min", "window.minimize"))
            .child(windowButton("tm-max", w.maximized ? "win-restore" : "win-max", "window.maximize"))
            .child(windowButton("tm-close", "win-close", "window.close")),
        ),
      );
  }
}
