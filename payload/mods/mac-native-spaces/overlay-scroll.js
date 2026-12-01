// A macOS-style overlay scrollbar: a thin rounded thumb that shows while the list scrolls and fades out after it stops.
// Usage: init → this.bar = overlayScroll(handle, cx); render → wrapper.relative().child(list.on_scroll_wheel(this.bar.wheel)).child(this.bar.thumb())
import { div } from "gpui-kit";

const SHOW_MS = 900, FADE_MS = 350;

export function overlayScroll(handle, cx) {
  let at = 0, hover = false;
  // Repaint while the thumb is visible or fading (the scroll offset settles after inertia too).
  cx.timer.every(50, (cx) => { if (at && Date.now() - at < SHOW_MS + FADE_MS + 100) cx.notify(); });
  return {
    wheel: (_e, cx) => { at = Date.now(); cx.notify(); },
    hover: (on, cx) => { hover = on; if (on) at = Date.now(); cx.notify(); },
    thumb() {
      const age = Date.now() - at;
      if (!at || age > SHOW_MS + FADE_MS) return div();
      let vp, cs, off;
      try { vp = handle.viewport_size(); cs = handle.content_size(); off = Math.abs(handle.offset().y); } catch { return div(); }
      if (!vp || !cs || cs.height <= vp.height + 1) return div();
      const h = Math.max(28, (vp.height * vp.height) / cs.height);
      const top = ((vp.height - h) * Math.min(off, cs.height - vp.height)) / (cs.height - vp.height);
      const fade = age <= SHOW_MS ? 1 : Math.max(0, 1 - (age - SHOW_MS) / FADE_MS);
      return div().absolute().right(3).top(top + 2).w(hover ? 8 : 6).h(Math.max(20, h - 4)).rounded(4)
        .bg("#ffffff59").opacity(fade);
    },
  };
}
