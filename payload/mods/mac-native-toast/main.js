// Notifications in the style of macOS (Herdr draws the rounded frame): an app-icon tile on the left, the title and up to two lines of text, "now" at the top right (a round close button on hover). Click runs the action
// (e.g. goes to the agent) and dismisses it.

import { View, div, image, svg } from "gpui-kit";
import { v_flex, h_flex } from "gpui-base";
import { props, closeOverlay, run, theme, layout, panes } from "herdr";

const DOT = { error: "blocked", warning: "working", success: "done", info: "accent" };
const GLYPH = { error: "!", warning: "!", success: "✓", info: "i" };

export default class MacNativeToast extends View {
  render(cx) {
    const t = theme();
    const p = props() ?? {};
    const glass = layout()?.window_blur === true;
    const login = /^([a-z0-9][a-z0-9_.-]{0,31}) needs login; run hc machine login \1$/.exec(p.body ?? "");
    const command = login ? `hc machine login ${login[1]}` : null;
    const title = login ? `${login[1]} needs a login` : p.title ?? "";
    const body = login ? null : p.body;
    const tone = t[DOT[p.level] ?? "accent"];
    // Herdr's own agent toasts carry no icon: take it from the agent's terminal.
    const term = p.action?.args?.terminal;
    const icon = p.icon ?? (term ? panes().find(x => x.terminal === term)?.program?.icon : null);

    const tile = div().size(34).flex_none().rounded(9).flex().items_center().justify_center()
      .bg(glass ? "#ffffff1a" : "#3a3b40").border_1().border_color("#ffffff14")
      .child(icon
        ? image(icon).w(20).h(20)
        : div().size(18).rounded(9).bg(tone).flex().items_center().justify_center()
            .text_size(11).font_bold().text_color("#ffffff").child(GLYPH[p.level] ?? "i"));

    const corner = this.hover
      ? div().id("toast-close").size(18).flex_none().rounded(9).flex().items_center().justify_center()
          .bg("#ffffff1a").text_color(t.muted).cursor_pointer()
          .hover(s => s.bg("#ffffff2e").text_color(t.foreground))
          .on_click((_e, cx) => { cx.stop_propagation(); closeOverlay(p.overlay); })
          .child(svg("mods/pane/close.svg").size(10))
      : div().flex_none().text_size(11).text_color(t.dim).child("now");

    return h_flex()
        .id("toast")
        .when(p.fitHeight, el => el.w_full().min_h(70).flex_none().py(12))
        .when(!p.fitHeight, el => el.size_full())
        .px(14)
        .gap(12)
        .items_center()
        .bg(glass ? "#1c1d20f0" : "#2a2b2e")
        .cursor_pointer()
        .on_hover((on, cx) => { this.hover = on; cx.notify(); })
        .hover(s => s.bg(glass ? "#26272bf0" : "#303135"))
        .on_click(() => {
          if (p.action?.name) run(p.action.name, p.action.args ?? {});
          closeOverlay(p.overlay);
        })
        .child(tile)
        .child(
          v_flex().flex_1().min_w(0).gap(1)
            .child(h_flex().gap(8).items_center()
              .child(div().flex_1().min_w(0).truncate().font_semibold().text_size(13).text_color(t.foreground).child(title))
              .child(corner))
            .when(Boolean(body), el => el.child(div().when(!p.fitHeight, el => el.truncate()).text_size(12).text_color("#ebebf5a6").child(body)))
            .when(Boolean(login), el => el.child(h_flex().gap(8).items_center()
              .child(div().flex_1().min_w(0).truncate().tooltip(command).text_size(12).text_color("#ebebf5a6").child(command))
              .child(div().id("toast-login-copy").flex_none().px(8).py(2).rounded(6).bg("#ffffff1a")
                .text_size(12).text_color(t.foreground).cursor_pointer().hover(s => s.bg("#ffffff2e"))
                .on_click((_e, cx) => { cx.stop_propagation(); cx.write_to_clipboard(command); this.copied = true; cx.notify(); })
                .child(this.copied ? "Copied" : "Copy")))),
        );
  }
}
