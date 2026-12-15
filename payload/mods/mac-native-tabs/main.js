// Based on kppv/herdr-mac-native. Modified in herdr-layouts to handle tab move shortcuts.
import { View, div, svg, image } from "gpui-kit";
import { h_flex, ScrollHandle } from "gpui-base";
import { spaces, panes, run, openOverlay, theme, window, shared, setShared, layout, settings, nextCommand } from "herdr";
import { PANE_DRAG, canMovePane, movePane, passedThreshold } from "./pane-drag.js";
import PaneGrid from "./pane-grid.js";

const TAB_DRAG = "tab-drag.source";

function find(node, id) {
  if (node?.id === id) return node;
  for (const child of node?.children ?? []) {
    const found = find(child, id);
    if (found) return found;
  }
  return null;
}

function contains(bounds, { x, y }) {
  return bounds && x >= bounds.x && x < bounds.x + bounds.width
    && y >= bounds.y && y < bounds.y + bounds.height;
}

function clearPaneDrag() {
  if (shared(PANE_DRAG)) setShared(PANE_DRAG, null);
}

// Same as the agents mod: drops a status glyph, keeps a leading bracket or quote.
const clean = (s) => (s ?? "").replace(/^[^\p{L}\p{N}\p{Ps}\p{Pi}]+/u, "").replace(/^\[ [!.] \] /, "").trim();

// A tab Herdr named (unnamed, or after its program) follows its agent's live
// title, as the agents list does; a name the person gave stays.
function label(tab, lead) {
  const prog = lead?.program?.name;
  const base = tab.named ? tab.name : prog ?? "Terminal";
  if (!lead?.program?.agent) return base;
  const live = clean(lead.title);
  // clean() would strip a path's leading ~ or /: test the title with only its status glyph gone.
  const path = /^[~/]|^[A-Za-z]:\\/.test((lead.title ?? "").replace(/^[^\p{L}\p{N}~/]+/u, ""));
  const telling = live && live !== lead.terminal && live !== prog && !path && !live.includes("@") && live.toLowerCase() !== lead.program.key;
  return (tab.name === prog || !tab.named) && telling ? live : base;
}

// A color with white laid over it at `alpha` (0..1): what a translucent white fill looks like on that color.
function lighten(hex, alpha) {
  const m = /^#([0-9a-f]{6})/i.exec(hex ?? "");
  if (!m) return hex;
  const n = parseInt(m[1], 16), mix = (c) => Math.round(c + (255 - c) * alpha).toString(16).padStart(2, "0");
  return `#${mix(n >> 16)}${mix((n >> 8) & 255)}${mix(n & 255)}`;
}

export default class Tabs extends View {
  init(_props, cx) {
    this.pressed = null;
    this.movingPane = false;
    this.grid = new PaneGrid();
    if (shared(PANE_DRAG)) setShared(PANE_DRAG, null);
    this.scroll = ScrollHandle.new();
    try { this.panels = JSON.parse(localStorage.getItem("panels") ?? "{}"); } catch { this.panels = {}; }
    if (!this.panels || typeof this.panels !== "object" || Array.isArray(this.panels)) this.panels = {};
    this.swipe = { acc: 0, steps: 0, at: 0, last: 0 };
    cx.spawn(async (cx) => {
      for (;;) {
        const command = await nextCommand();
        if (command === "move-left") this.moveActiveTab(-1);
        if (command === "move-right") this.moveActiveTab(1);
        if (command === "toggle-pane-grid") this.grid.toggle(spaces().find((space) => space.active), cx);
      }
    });
  }

  moveActiveTab(offset) {
    const space = spaces().find((space) => space.active);
    if (!space) return;
    const index = space.tabs.findIndex((tab) => tab.active);
    const next = index + offset;
    if (index >= 0 && next >= 0 && next < space.tabs.length) {
      run("tab.move", { id: space.tabs[index].id, index: next + 1 });
    }
  }

  submitPaneDrop(drag, tabId, target, position, cx) {
    const space = spaces().find((s) => s.active);
    const tab = space?.tabs.find((t) => t.id === tabId);
    if (this.movingPane || !tab || drag.tab === tabId || !passedThreshold(drag, position)
      || !canMovePane(panes().find((p) => p.pane === drag.pane && p.tab === drag.tab))) return;

    this.movingPane = true;
    cx.spawn(async (cx) => {
      try {
        await movePane(drag, space, tab, target, cx);
      } finally {
        this.movingPane = false;
        cx.notify();
      }
    });
  }

  releaseGrip(e, cx) {
    const drag = shared(PANE_DRAG);
    if (!drag?.grip || !contains(e.bounds, e.position)) return;
    cx.timer.after(0, (cx) => {
      const drop = this.gripDrop;
      if (drop?.pressedAt === drag.pressedAt) this.gripDrop = null;
      // A regular release handler clears the gesture if the native grip was
      // cancelled (for example with Escape). Let it run before moving anything.
      if (shared(PANE_DRAG)?.pressedAt !== drag.pressedAt) return;
      clearPaneDrag();
      if (drop?.pressedAt === drag.pressedAt && contains(e.bounds, e.position)) {
        this.submitPaneDrop(drag, drop.tab, drop.target, e.position, cx);
      }
    });
  }

  // One tab per wheel notch. A touchpad or smooth-scrolling mouse sends many
  // small events per gesture: a short swipe or one smoothed notch (about
  // 25 px) switches one tab, a longer swipe keeps going a tab per 60 px, at
  // most one every 100 ms so each shows.
  wheel(e) {
    if (e.delta_lines) {
      if (e.delta_lines.y) run(e.delta_lines.y > 0 ? "tab.prev" : "tab.next");
      return;
    }
    const s = this.swipe, now = Date.now();
    // Phases often arrive only as moves (a macOS touchpad included): a pause
    // or a turn starts a new gesture.
    if (e.touch_phase === "started" || now - s.at > 250 || e.delta.y * s.acc < 0) Object.assign(s, { acc: 0, steps: 0 });
    s.at = now;
    s.acc += e.delta.y;
    const need = s.steps ? 60 : 20;
    if (Math.abs(s.acc) < need || now - s.last < 100) return;
    s.acc -= Math.sign(s.acc) * need;
    s.steps++;
    s.last = now;
    run(e.delta.y > 0 ? "tab.prev" : "tab.next");
  }

  // The side panel is remembered per space: switching shows that space's choice
  // (closed if it never had one), and opening or closing it records it.
  syncPanel(space, panel, body, enabled) {
    if (!space || !panel) return;
    const now = panel.hidden ? null : body?.active ?? null;
    if (space.id !== this.space) {
      const first = this.space === undefined;
      this.space = space.id; this.pending = null;
      if (!(first && !(space.id in this.panels))) {
        const stored = this.panels[space.id] ?? null, want = enabled.includes(stored) ? stored : null;
        if (want !== now) {
          this.pending = { want, until: Date.now() + 1000 };
          if (want) { run("layout.select", { stack: "panel-body", child: want }); run("layout.show", { id: "panel" }); }
          else run("layout.hide", { id: "panel" });
          return;
        }
      }
    }
    // Until the restore lands (or something else won), the old state isn't a choice.
    if (this.pending) {
      if (this.pending.want !== now && Date.now() < this.pending.until) return;
      this.pending = null;
    }
    if (this.panels[space.id] === now) return;
    this.panels[space.id] = now;
    localStorage.setItem("panels", JSON.stringify(this.panels));
  }

  render(cx) {
    const t = theme();
    const space = spaces().find(p => p.active);
    this.grid.observe(space, cx);
    const shown = space?.tabs ?? [];
    const active = shown.findIndex(tab => tab.active);
    const paneDrag = shared(PANE_DRAG);
    const selected = shown[active]?.id;
    if (selected !== this.selected || active !== this.selectedIndex) {
      this.selected = selected;
      this.selectedIndex = active;
      if (active >= 0) this.scroll.scroll_to_item(active);
    }
    const stop = (_e, cx) => cx.stop_propagation();
    // Over glass (window_blur) the bar sits on the blurred desktop: give the track and buttons a dark backing.
    const glass = layout()?.window_blur === true, backing = "#00000059", backingHover = "#0000008c", raisedGlass = "#ffffff1f", edge = glass ? "#ffffff2e" : t.border; // macOS-like hairline on glass
    const button = (id, label, action) => div().id(id).size(32).flex_none().flex().items_center().justify_center().rounded(16).border(1).border_color(edge).bg(glass ? backing : t.hover).text_size(16).text_color(t.muted).hover(s => s.bg(glass ? backingHover : t.selected).text_color(t.foreground))
      .on_mouse_down("left", stop).on_click(action).child(label);
    const CHIP = 20, STEP = 11; // chip size and how far each next chip sits to the right (9px overlap)
    // Each chip ringed in the tab's own fill and painted before the one to its left, so the first
    // (focused) chip lies on top and each one to its right tucks under its neighbour.
    const iconStack = (c, list) => {
      const ring = c.active ? "#2f3034" : lighten(t.canvas, 0.04);
      const fill = c.active ? "#3a3b40" : lighten(t.canvas, 0.1);
      const chip = (k) => div().absolute().top(0).left(k * STEP).size(CHIP).flex().items_center().justify_center().rounded(CHIP / 2)
        .bg(fill).border(1.5).border_color(ring);
      const shown = list.length > 3 ? list.slice(0, 3) : list;
      const chips = shown.map((p, k) => chip(k)
        .child(p.tint ? svg(p.icon).size(11).text_color(c.active ? t.foreground : t.muted) : image(p.icon).size(11)));
      if (list.length > 3) chips.push(chip(3).text_size(9.5).font_semibold().text_color(t.muted).child(`+${list.length - 3}`));
      return div().relative().flex_none().h(CHIP).w(CHIP + (chips.length - 1) * STEP).children(chips.reverse());
    };
    const item = (c, i) => {
      const lead = panes().find(p => p.tab === c.id && p.program?.agent) ?? panes().find(p => p.tab === c.id);
      const program = lead?.program;
      const name = label(c, lead);
      // Several panes: their programs as overlapping chips, the lead pane's first.
      // One chip per pane: the focused pane's first, then the rest oldest first (terminal ids grow
      // with age: t2n < t2q); a pane whose program has no icon (a plain shell) shows the terminal glyph.
      const age = (p) => p.terminal ? parseInt(p.terminal.slice(1), 36) : Infinity;
      const stack = panes().filter(p => p.tab === c.id).sort((x, y) => (y.focused - x.focused) || age(x) - age(y))
        .map(p => p.program?.icon ? p.program : { icon: "mods/workspace-chrome/terminal.svg", tint: true });
      return h_flex().id(`tab-${c.id}`).h_full().flex_none().pl(14).pr(c.active ? 7 : 14).gap(7).rounded(15).items_center().text_size(13)
        // A rename or status dot on this or an earlier tab can push the active one out.
        .when(i <= active, el => el.on_size_change((_size, cx) => { this.scroll.scroll_to_item(active); cx.notify(); }))
        .border(1).border_color(c.active ? (glass ? "#ffffff38" : "#ffffff24") : "#00000000").when(c.active, el => el.bg(glass ? raisedGlass : "#2f3034").when(!glass, el => el.shadow_sm()).font_semibold()).text_color(c.active ? "#ffffff" : t.muted)
        .when(!c.active, el => el.hover(s => s.bg("#ffffff0d").text_color(t.foreground)))
        .on_mouse_down("left", (e, cx) => {
          cx.stop_propagation();
          clearPaneDrag();
          this.pressed = i;
          if (e.click_count === 2) run("tab.rename", { id: c.id });
          if (e.click_count === 1) {
            setShared(TAB_DRAG, { tab: c.id, space: space.id, start: e.position, pressedAt: Date.now() });
          }
        })
        .on_window_mouse_up("left", (e) => {
          const drag = shared(PANE_DRAG);
          if (drag?.grip && contains(e.bounds, e.position)) {
            this.gripDrop = { pressedAt: drag.pressedAt, tab: c.id, target: lead };
          }
        })
        .on_mouse_up("left", (e, cx) => {
          const from = this.pressed; this.pressed = null;
          const drag = shared(PANE_DRAG);
          if (drag) {
            clearPaneDrag();
            if (!drag.grip) this.submitPaneDrop(drag, c.id, lead, e.position, cx);
            cx.stop_propagation();
            return;
          }
          if (from !== null && from !== i) run("tab.move", { id: shown[from].id, index: space.tabs.findIndex(x => x.id === c.id) + 1 });
          else run("tab.select", { id: c.id });
        })
        .on_mouse_down("right", (_e, cx) => { cx.stop_propagation(); openOverlay({ mod: "menu", kind: "popup", width: 200, props: { tab: "tab", target: { id: c.id, space: space.id } } }); })
        .when(stack.length < 2 && Boolean(program?.icon), el => el.child(program.tint ? svg(program.icon).size(14).text_color(t.muted) : image(program.icon).size(14)))
        .when(stack.length >= 2, el => el.child(iconStack(c, stack)))
        .child(div().max_w(200).truncate().child(c.zoomed ? `${name} Z` : name))
        .when(c.status === "working", el => el.child(svg("mods/workspace-chrome/spinner.svg").size(12).flex_none().text_color(t.working).spin(900)))
        .when(c.status === "blocked" || c.status === "done", el => el.child(div().size(6).rounded(3).bg(t[c.status])))
        .when(c.active, el => el.child(div().id(`close-${c.id}`).size(18).flex_none().flex().items_center().justify_center().rounded(9)
          .text_color(t.dim).hover(s => s.bg(glass ? "#ffffff24" : "#ffffff1a").text_color(t.foreground)).on_mouse_down("left", stop).on_click((_e, cx) => { cx.stop_propagation(); run("tab.close", { id: c.id }); }).child(svg("mods/pane/close.svg").size(12))));
    };
    const root = layout(), sidebar = find(root, "sidebar"), w = window();
    // Old saved rails and a dragged-narrow sidebar can be smaller than the window buttons.
    const lightsPadding = w?.platform === "macos" && w.titlebar === "none" && !w.fullscreen && root?.traffic_lights
      ? Math.max(0, (root.traffic_lights[0] + 64) / settings().zoom - (sidebar?.hidden ? 0 : sidebar?.size?.px ?? 0))
      : 0;
    const panel = find(root, "panel"), body = find(root, "panel-body");
    const enabled = (shared("workspace.panels") ?? ["files", "changes"]).filter(id => find(root, id));
    this.syncPanel(space, panel, body, enabled);
    const panelButton = (id, label, icon) => {
      const on = panel && !panel.hidden && body?.active === id;
      return h_flex().id(`panel-${id}`).h(32).px(14).gap(6).flex_none().items_center().rounded(16).border(1).border_color(edge)
        .text_size(13).bg(on ? (glass ? "#2b2c30b3" : t.selected) : (glass ? backing : t.hover)).text_color(on ? t.accent : t.muted)
        .cursor_pointer().hover(s => s.bg(glass ? (on ? "#36373bbf" : backingHover) : on ? "#ffffff29" : t.selected).text_color(on ? t.accent : t.foreground)).on_mouse_down("left", stop)
        .on_click(() => {
          if (on) run("layout.hide", { id: "panel" });
          else { run("layout.select", { stack: "panel-body", child: id }); run("layout.show", { id: "panel" }); }
        }).child(svg(icon).size(14)).child(label);
    };
    return h_flex().id("mac-native-tab-bar").size_full().min_w(0).pl(lightsPadding).gap(8).items_center()
      .on_mouse_up("left", () => { this.pressed = null; clearPaneDrag(); })
      .on_window_mouse_up("left", (e, cx) => {
        if (!contains(e.bounds, e.position)) this.pressed = null;
        const drag = shared(TAB_DRAG);
        if (!drag) return;
        cx.timer.after(0, () => {
          if (shared(TAB_DRAG)?.pressedAt === drag.pressedAt) {
            setShared(TAB_DRAG, null);
          }
        });
      })
      .on_mouse_down_out(() => {
        this.pressed = null;
        clearPaneDrag();
        if (shared(TAB_DRAG)) setShared(TAB_DRAG, null);
      })
      .when(Boolean(paneDrag), el => el.on_window_mouse_move(e => {
        if (e.pressed_button !== "left") clearPaneDrag();
      }))
      .child(h_flex().id("tab-scroll").flex_initial().min_w(0).h(34).p(2).gap(2).items_center().rounded(17).bg(glass ? backing : "#ffffff0a").border(1).border_color(glass ? edge : "#ffffff0d").overflow_x_scroll().track_scroll(this.scroll)
        .on_size_change((_size, cx) => { if (active >= 0) { this.scroll.scroll_to_item(active); cx.notify(); } })
        .on_window_mouse_up("left", (e, cx) => this.releaseGrip(e, cx))
        .children(shown.map(item)))
      .child(div().flex_1().min_w(0))
      .child(button("tab-new", svg("mods/workspace-chrome/plus.svg").size(15), () => openOverlay({ mod: "new-menu", kind: "popup", width: 250, height: 512 })))
      .when(enabled.includes("files"), el => el.child(panelButton("files", "Files", "mods/files/file.svg")))
      .when(enabled.includes("changes"), el => el.child(panelButton("changes", "Changes", "mods/changes/changes.svg")))
      .when(w?.buttons, el => el.child(button("minimize", w.platform === "windows" ? svg("mods/mac-native-tabs/win-min.svg").size(16) : "−", () => run("window.minimize")))
        .child(button("maximize", w.platform === "windows" ? svg(`mods/mac-native-tabs/${w.maximized ? "win-restore" : "win-max"}.svg`).size(16) : "□", () => run("window.maximize")))
        .child(button("close-window", w.platform === "windows" ? svg("mods/mac-native-tabs/win-close.svg").size(16) : svg("mods/pane/close.svg").size(13), () => run("window.close"))));
  }
}
