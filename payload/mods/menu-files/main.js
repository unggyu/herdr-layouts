// Context menus (Herdr's items). Opened as a popup with
// props { tab: "pane" | "tab" | "space" | "global", target }.
// ↑/↓ move, Enter runs, Esc closes. An item is [label, command, args];
// a command "worktree" opens the worktree dialog instead.

import { View, div, svg } from "gpui-kit";
import { v_flex, h_flex } from "gpui-base";
import { run, props, closeOverlay, openOverlay, theme, keys, terminals, spaces, panes, exec, appHome, checking, window, settings } from "herdr";

// Where a space is now: its first terminal's live folder, else where it was made.
function place(s) {
  const tabs = new Set((s.tabs ?? []).map((c) => c.id));
  return panes().find((p) => tabs.has(p.tab) && p.cwd)?.cwd || s.folder;
}

// A space's checkout: "main" (a repo's own), "linked" (a worktree), or null.
async function checkout(folder, on) {
  const top = await exec("git", ["rev-parse", "--show-toplevel"], { cwd: folder, on });
  const common = await exec("git", ["rev-parse", "--path-format=absolute", "--git-common-dir"], { cwd: folder, on });
  if (top.code !== 0 || common.code !== 0) return null;
  return common.stdout.trim() === `${top.stdout.trim()}/.git` ? "main" : "linked";
}

function tabTargets(tab) {
  return panes().filter(pane => pane.tab === tab && /^t[0-9a-z]+$/.test(pane.terminal ?? ""))
    .map(({pane, terminal, name, title}) => ({pane, terminal, label: name || title}));
}

function sessionItems(tab, paneTarget) {
  return [
    ["모든 스페이스의 모든 탭 복원", "codex.resume-batch", {scope: "all"}],
    ["현재 탭 복원", "codex.resume-batch", {tab}],
    ["세션 ID", "codex.sessions", paneTarget ?? {tab}],
  ];
}

function items(p, git) {
  p = p ?? {};
  const tg = p.target ?? {};
  switch (p.tab) {
    case "pane": {
      // A kept sub-agent can go back under its parent, still running.
      const all = terminals();
      const term = all.find((t) => t.address === tg.terminal);
      const parent = term?.parent && all.find((t) => t.address === term.parent);
      // Once they go to the program, Shift+right-click still opens this menu.
      const toProgram = term?.labels?.["herdr.right-click"] === "program";
      const hasSessions = tg.terminal && /^t[0-9a-z]+$/.test(tg.terminal) && window()?.platform === "windows";
      return [
        ...(hasSessions ? sessionItems(panes().find(pane => pane.pane === tg.pane)?.tab,
          {pane: tg.pane, terminal: tg.terminal}) : []),
        ...(tg.terminal ? [[`터미널 ID 복사: ${tg.terminal}`, "terminal.copy_id", { terminal: tg.terminal }]] : []),
        ["기본 앱으로 열기", "file.open", { terminal: tg.terminal }],
        ["파일 탐색기에서 보기", "file.reveal", { terminal: tg.terminal }],
        ["대화 이력·복구", "session.history", { terminal: tg.terminal }],
        ["Split right", "pane.split", { direction: "right", pane: tg.pane }],
        ["Split down", "pane.split", { direction: "down", pane: tg.pane }],
        ["Zoom", "pane.zoom", { pane: tg.pane }],
        ...(term
          ? [
              toProgram
                ? ["Use Herdr right-click menu", "terminal.right_click", { terminal: term.address, to: "menu" }]
                : ["Send right-clicks to pane", "terminal.right_click", { terminal: term.address, to: "program" }],
            ]
          : []),
        ...(parent ? [[`Send back to ${parent.name || parent.address}`, "terminal.park", { terminal: term.address }]] : []),
        ["Close pane", "pane.close", { pane: tg.pane }],
      ];
    }
    case "tab":
      return [
        ...(window()?.platform === "windows" && tabTargets(tg.id).length
          ? sessionItems(tg.id) : []),
        ["Rename", "tab.rename", { id: tg.id }],
        ["New tab", "tab.new", { space: tg.space }],
        ["Close", "tab.close", { id: tg.id }],
      ];
    case "space":
      return [
        ["Rename", "space.rename", { id: tg.id }],
        ...(git ? [["New worktree", "worktree", { space: tg.id, action: "new" }], ["Open worktree", "worktree", { space: tg.id, action: "open" }]] : []),
        ...(git === "linked" ? [["Remove worktree", "worktree", { space: tg.id, action: "remove" }]] : []),
        ["Close", "space.close", { id: tg.id }],
      ];
    default:
      return [
        ["New space", "space.new", {}],
        ["Keybinds", "app.help", {}],
        ["Theme: graphite", "app.theme", { name: "graphite" }],
        ["Theme: ink", "app.theme", { name: "ink" }],
        ["Theme: moss", "app.theme", { name: "moss" }],
        ["Theme: atom one dark", "app.theme", { name: "atom-one-dark" }],
      ];
  }
}

function menuIcon(command) {
  if (command === "file.reveal") return "mods/terminals-pane-files/folder.svg";
  const name = command.endsWith(".close") ? "x" : command.endsWith(".rename") ? "square-pen" : command.endsWith(".new") ? "plus" : command === "worktree" ? "git-branch" : command === "app.help" ? "terminal" : command === "app.theme" ? "settings" : command === "pane.split" ? "panel-right" : command === "pane.zoom" ? "square" : "terminal";
  return `mods/workspace-chrome/${name}.svg`;
}

// The key bound to a command, for the hint on the right.
function shortcut(name, args) {
  // `pane.split:right` binds pane.split with { direction: "right" }.
  const value = args && Object.values(args)[0];
  const k = keys().find((b) => b.section === "global" && (b.action === name || b.action === `${name}:${value}`));
  return k ? k.keys : "";
}

export default class Menu extends View {
  init(_props, cx) {
    this.at = 0;
    this.git = null;
    this.sessions = [];
    this.sessionMessage = "세션 ID를 불러오는 중…";
    this.handle = cx.focus_handle();
    this.handle.focus();
    const p = props();
    const target = p?.target;
    if (p?.tab === "codex-sessions" && target?.terminal && !checking()) {
      cx.spawn(async (cx) => {
        try {
          const home = settings()?.wsl ? appHome().replaceAll("\\", "/").replace(/^([a-z]):/i, (_, drive) => "/mnt/" + drive.toLowerCase()) : appHome();
          const result = await exec(settings()?.wsl ? "/usr/bin/python3" : "__HERDR_PYTHON__", [
            "-I", `${home}/mods/menu-files/codex_sessions.py`, "list",
            target.terminal, target.pane,
          ], {timeout: 120000});
          const data = JSON.parse(result.stdout);
          if (result.code !== 0 || data.error) throw new Error(data.error || result.stderr);
          this.sessions = data.sessions.map(({id, title, provider}) => [
            `${target.terminal} · ${provider === "claude" ? "Claude Code" : "Codex"} · ${title || "제목을 확인할 수 없음"}`, "codex.paste",
            {...target, created: data.created, id, provider},
          ]);
          this.sessionMessage = "기록된 세션 ID가 없습니다.";
        } catch {
          this.sessionMessage = "세션 ID를 불러오지 못했습니다.";
        }
        cx.notify();
      });
    }
    const space = p?.tab === "space" && spaces().find((s) => s.id === p.target?.id);
    const folder = space && place(space);
    if (folder)
      cx.spawn(async (cx) => {
        this.git = await checkout(folder, space.machine).catch(() => null);
        cx.notify();
      });
  }

  rows() {
    const context = props();
    if (context?.tab !== "codex-sessions") return items(context, this.git);
    const {tab, terminal} = context.target;
    if (terminal) {
      if (!this.sessions.length) return [];
      return [
        ["이 페인에 최신 세션 ID 붙여넣기", "codex.paste", this.sessions[0][2]],
        ...this.sessions,
      ];
    }
    return [
      ["현재 탭에 최신 세션 ID만 붙여넣기", "codex.paste-tab", {tab}],
      ...tabTargets(tab).map(({pane, terminal, label}) => [
        label ? `${terminal} · ${label}` : terminal, "codex.sessions", {pane, terminal},
      ]),
    ];
  }

  choose(i, cx) {
    const it = this.rows()[i];
    if (!it) return;
    const context = props();
    closeOverlay(context?.overlay);
    if (it[1] === "terminal.copy_id") run("wsl-clipboard.copy-id:" + it[2].terminal);
    else if (it[1] === "codex.sessions") {
      openOverlay({ mod: "menu-files", kind: "popup", width: 545, height: 400,
        props: { tab: "codex-sessions", target: it[2] } });
    }
    else if (it[1] === "codex.paste") {
      run("wsl-clipboard.paste-codex:" + JSON.stringify({targets: [it[2]]}));
    }
    else if (it[1] === "codex.paste-tab" || it[1] === "codex.resume-batch") {
      run("wsl-clipboard.paste-codex:" + JSON.stringify({
        ...it[2], batch: true, resume: it[1] === "codex.resume-batch", targets: [],
      }));
    }
    else if (it[1] === "session.history") openOverlay({mod:"session-history",kind:"dialog",width:1000,height:680,props:it[2]});
    else if (it[1] === "file.open") run("wsl-clipboard.open:" + it[2].terminal);
    else if (it[1] === "file.reveal") run("wsl-clipboard.reveal:" + it[2].terminal);
    else if (it[1] === "worktree") openOverlay({ mod: "worktree", kind: "dialog", ...(it[2].action === "open" ? { width: 560, height: 480 } : { width: 440, height: 260 }), props: it[2] });
    else run(it[1], it[2]);
  }

  render(cx) {
    const t = theme();
    const list = this.rows();
    const isHistory = props()?.tab === "codex-sessions";
    return v_flex()
      .id("menu")
      .track_focus(this.handle)
      .w_full()
      .min_h(0)
      .p(5)
      .bg(t.popover)
      .text_size(12.8)
      .when(isHistory || props()?.tab === "pane", el => el.h_full().overflow_y_scrollbar())
      .on_key_down((e, cx) => {
        if (e.key === "escape") closeOverlay(props().overlay);
        else if (!list.length) return;
        else if (e.key === "down") this.at = (this.at + 1) % list.length;
        else if (e.key === "up") this.at = (this.at + list.length - 1) % list.length;
        else if (e.key === "enter") this.choose(this.at, cx);
        else return;
        cx.notify();
      })
      .children(
        list.map((it, i) =>
          v_flex()
            .when(i > 0 && (it[1].endsWith(".close") || it[1] === "app.help" || (it[1] === "app.theme" && list[i - 1][1] !== "app.theme")), el => el.child(div().mx(7).my(4).h(1).bg(t.border)))
            .child(h_flex()
            .id(`mi-${i}`)
            .h(isHistory && it[2].id ? 46 : 31)
            .px(8)
            .gap(9)
            .rounded(7)
            .items_center()
            .justify_between()
            .text_color(t.foreground)
            .when(i === this.at, (el) => el.bg(t.selected))
            .hover((s) => s.bg(t.hover))
            .on_click((_e, cx) => this.choose(i, cx))
            .child(svg(menuIcon(it[1])).size(14).flex_none().text_color(t.muted))
            .child(v_flex().flex_1().min_w(0)
              .child(div().truncate().child(it[0]))
              .when(isHistory && Boolean(it[2].id), el => el.child(div().text_size(11).text_color(t.muted).child(it[2].id))))
            .child(div().text_size(11).text_color(t.dim).child(shortcut(it[1], it[2])))),
        ),
      )
      .when(isHistory && Boolean(props()?.target?.terminal) && this.sessions.length === 0,
        el => el.child(div().p(8).text_color(t.muted).child(this.sessionMessage)));
  }
}
