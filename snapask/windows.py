"""从 ask_screen.py 抽出四个独立窗口：历史 / 成就 / 快捷键 / 预设问题。

这些类共用主文件的控件与工具函数，因此通过 install() 把主文件的命名空间
注入到本模块的 globals 里（在主文件加载完成后再调用，避免循环导入）。
"""
from __future__ import annotations

import json
import time
import traceback
from pathlib import Path

import tkinter as tk
from PIL import Image, ImageTk



def install(host_globals: dict) -> None:
    """把主文件的命名空间注入本模块，供下面的类直接使用。

    直接整体注入（而不是白名单），这样主文件以后新增工具函数时
    这些窗口也能直接用，不用再回来加一行。
    """
    for name, value in host_globals.items():
        if name.startswith("__"):
            continue
        globals()[name] = value


class HistoryWindow(tk.Toplevel):
    """本地对话历史：搜索、查看、复制、导出、删除。数据在 history.jsonl。"""

    def __init__(self, master, app):
        super().__init__(master)
        self.app = app
        self.records = history_load()
        self.shown = list(self.records)
        self.current = None
        self.withdraw()
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.configure(bg=C["window"])

        body = tk.Frame(self, bg=C["window"])
        body.pack(fill="both", expand=True, padx=S(16), pady=(S(12), S(14)))

        head = tk.Frame(body, bg=C["window"])
        head.pack(fill="x")
        tk.Label(head, text="对话历史", bg=C["window"], fg=C["text"],
                 font=(FONT_UI, F(13), "bold")).pack(side="left")
        self.count_lbl = tk.Label(head, text=f"　{len(self.records)} 条",
                                  bg=C["window"], fg=C["dimmer"],
                                  font=(FONT_UI, F(11)))
        self.count_lbl.pack(side="left")
        make_draggable(self, head)
        close = tk.Label(head, text="✕", bg=C["window"], fg=C["dimmer"],
                         font=(FONT_UI, F(12)), cursor="hand2")
        close.pack(side="right")
        close.bind("<Button-1>", lambda e: self.destroy())

        search = RoundedField(body, height=S(34), radius=S(11))
        search.pack(fill="x", pady=(S(10), S(8)))
        search.set_hint("搜索问题或回答…", show=True)
        search.entry.bind("<KeyRelease>", lambda e: self._filter(search.entry.get()),
                          add="+")

        split = tk.Frame(body, bg=C["window"])
        split.pack(fill="both", expand=True)

        left = tk.Frame(split, bg=C["window"], width=S(300))
        left.pack(side="left", fill="y")
        left.pack_propagate(False)
        self.listbox = tk.Listbox(left, bg=C["window"], fg=C["text"], bd=0,
                                  highlightthickness=0, activestyle="none",
                                  font=(FONT_UI, F(12)),
                                  selectbackground=C["accent_soft"],
                                  selectforeground=C["accent"],
                                  exportselection=False)
        self.listbox.pack(fill="both", expand=True, padx=(0, S(10)))
        self.listbox.bind("<<ListboxSelect>>", self._on_select)
        tk.Frame(split, bg=C["hairline"], width=1).pack(side="left", fill="y")

        right = tk.Frame(split, bg=C["window"])
        right.pack(side="left", fill="both", expand=True, padx=(S(12), 0))

        self.q_lbl = tk.Label(right, text="选择左侧一条记录", bg=C["window"],
                              fg=C["dim"], font=(FONT_UI, F(12), "bold"),
                              anchor="w", justify="left", wraplength=S(420))
        self.q_lbl.pack(fill="x")
        tk.Frame(right, bg=C["hairline"], height=1).pack(fill="x", pady=(S(8), S(8)))
        foot = tk.Frame(right, bg=C["window"])
        foot.pack(side="bottom", fill="x", pady=(S(10), 0))

        self.answer = tk.Text(right, bg=C["window"], fg=C["text"], bd=0,
                              highlightthickness=0, wrap="char", padx=0, pady=0,
                              font=(FONT_UI, F(13)), state="disabled")
        self.answer.pack(fill="both", expand=True)
        PillButton(foot, "复制回答", self._copy_answer, bg=C["accent_soft"],
                   hover="#dfe6ff", fg=C["accent"], font=(FONT_UI, F(11)),
                   padx=S(12), height=S(28), radius=S(13)).pack(side="left",
                                                                padx=(0, S(8)))
        PillButton(foot, "复制问题", self._copy_question, bg=C["panel2"],
                   hover="#e8ebef", fg=C["dim"], font=(FONT_UI, F(11)),
                   padx=S(12), height=S(28), radius=S(13)).pack(side="left",
                                                                padx=(0, S(8)))
        PillButton(foot, "导出全部", self._export_all, bg=C["panel2"],
                   hover="#e8ebef", fg=C["dim"], font=(FONT_UI, F(11)),
                   padx=S(12), height=S(28), radius=S(13)).pack(side="left",
                                                                padx=(0, S(8)))
        self.fav_btn = PillButton(foot, "☆ 收藏", self._toggle_fav,
                                  bg=C["panel2"], hover="#e8ebef", fg=C["dim"],
                                  font=(FONT_UI, F(11)), padx=S(10),
                                  height=S(28), radius=S(13))
        self.fav_btn.pack(side="left", padx=(0, S(8)))
        PillButton(foot, "删除这条", self._delete, bg=C["panel2"],
                   hover="#e8ebef", fg=C["dim"], font=(FONT_UI, F(11)),
                   padx=S(10), height=S(28), radius=S(13)).pack(side="left")

        self._fill_list()

        w, h = S(900), S(560)
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self.geometry(f"{min(w, sw - S(60))}x{min(h, sh - S(160))}"
                      f"+{(sw - w) // 2}+{(sh - h) // 2 - S(30)}")
        self.deiconify()
        self.lift()
        remember_position(self, self.app, "history")
        self.bind("<Escape>", lambda e: self.destroy())
        self.after(30, lambda: apply_popup_chrome(self))

    def _fill_list(self, select=None) -> None:
        self.listbox.delete(0, "end")
        self._row_records = []

        def add_header(text: str) -> None:
            self.listbox.insert("end", text)
            self._row_records.append(None)
            try:
                self.listbox.itemconfigure("end", foreground=C["dimmer"])
            except tk.TclError:
                pass

        def add_rec(rec: dict) -> None:
            ts = str(rec.get("ts") or "")[-11:]
            q = str(rec.get("question") or "").replace("\n", " ")[:34]
            mark = "★ " if rec.get("fav") else ""
            self.listbox.insert("end", f" {mark}{ts}  {q}")
            self._row_records.append(rec)

        favs = [r for r in self.shown if r.get("fav")]
        rest = [r for r in self.shown if not r.get("fav")]
        if favs:
            add_header(" ── 收藏 ──")
            for rec in favs:
                add_rec(rec)
        date = None
        for rec in rest:
            d = str(rec.get("ts") or "")[:10] or "未知日期"
            if d != date:
                add_header(f" ── {d} ──")
                date = d
            add_rec(rec)

        target = select
        if target is None:
            target = self.current if self.current in self.shown else None
        if target is None:
            target = self.shown[0] if self.shown else None
        if target is not None:
            for i, rec in enumerate(self._row_records):
                if rec is target:
                    self.listbox.selection_set(i)
                    self.listbox.see(i)
                    break
            self._show(target)

    def _filter(self, text: str) -> None:
        key = (text or "").strip().lower()
        if not key:
            self.shown = list(self.records)
        else:
            self.shown = [r for r in self.records
                          if key in str(r.get("question", "")).lower()
                          or key in str(r.get("answer", "")).lower()]
        self.count_lbl.configure(text=f"　{len(self.shown)} 条")
        self._fill_list()

    def _on_select(self, _e=None) -> None:
        sel = self.listbox.curselection()
        if not sel:
            return
        idx = sel[0]
        rows = getattr(self, "_row_records", [])
        if 0 <= idx < len(rows) and rows[idx] is not None:
            self._show(rows[idx])

    def _show(self, rec: dict) -> None:
        self.current = rec
        q = str(rec.get("question") or "")
        meta = f"{rec.get('ts', '')}　{rec.get('model', '')}"
        self.q_lbl.configure(text=f"{q}\n{meta}")
        self.answer.configure(state="normal")
        self.answer.delete("1.0", "end")
        self.answer.insert("1.0", str(rec.get("answer") or ""))
        self.answer.configure(state="disabled")
        try:
            self.fav_btn.itemconfigure(
                self.fav_btn._text,
                text="★ 已收藏" if rec.get("fav") else "☆ 收藏")
        except Exception:
            pass

    def _copy_answer(self) -> None:
        if not self.current:
            return
        try:
            self.clipboard_clear()
            self.clipboard_append(str(self.current.get("answer") or ""))
            self.app.toast("已复制回答")
        except tk.TclError:
            pass

    def _copy_question(self) -> None:
        if not self.current:
            return
        try:
            self.clipboard_clear()
            self.clipboard_append(str(self.current.get("question") or ""))
            self.app.toast("已复制问题")
        except tk.TclError:
            pass

    def _export_all(self) -> None:
        try:
            out = (desktop_dir() /
                   f"截问历史_{time.strftime('%Y%m%d_%H%M%S')}.md")
            parts = ["# 截问 SnapAsk · 对话历史\n"]
            for rec in self.shown:
                parts.append(f"## {rec.get('ts', '')} · {rec.get('model', '')}\n")
                parts.append(f"**问：** {rec.get('question', '')}\n")
                parts.append(f"{rec.get('answer', '')}\n")
            out.write_text("\n".join(parts), encoding="utf-8")
            self.app.toast(f"已导出 {out.name}")
        except Exception as exc:  # noqa: BLE001
            log(traceback.format_exc())
            self.app.toast(f"导出失败：{exc}")

    def _save_records(self) -> None:
        try:
            import json as _json
            with open(HISTORY_PATH, "w", encoding="utf-8") as f:
                for rec in reversed(self.records):
                    f.write(_json.dumps(rec, ensure_ascii=False) + "\n")
        except Exception:
            log(traceback.format_exc())

    def _toggle_fav(self) -> None:
        rec = self.current
        if not rec:
            return
        rec["fav"] = not bool(rec.get("fav"))
        self._save_records()
        self._fill_list(select=rec)
        self.app.toast("已收藏" if rec.get("fav") else "已取消收藏")

    def _delete(self) -> None:
        if not self.current:
            return
        target = self.current
        self.records = [r for r in self.records if r is not target]
        try:
            import json as _json
            with open(HISTORY_PATH, "w", encoding="utf-8") as f:
                for rec in reversed(self.records):
                    f.write(_json.dumps(rec, ensure_ascii=False) + "\n")
        except Exception:
            log(traceback.format_exc())
        self.current = None
        self.shown = list(self.records)
        self.count_lbl.configure(text=f"　{len(self.shown)} 条")
        self._fill_list(select=None)
        self.app.toast("已删除")


class AchievementsWindow(tk.Toplevel):
    """成就面板：列出全部徽章、解锁状态与进度。"""

    def __init__(self, master, app):
        super().__init__(master)
        self.app = app
        self.withdraw()
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.configure(bg=C["window"])

        data = getattr(app, "stats", None)
        data = data.data if data is not None else {}
        unlocked = set(data.get("unlocked") or [])

        body = tk.Frame(self, bg=C["window"])
        body.pack(fill="both", expand=True, padx=S(20), pady=(S(16), S(16)))

        head = tk.Frame(body, bg=C["window"])
        head.pack(fill="x", pady=(0, S(10)))
        tk.Label(head, text="成就", bg=C["window"], fg=C["text"],
                 font=(FONT_UI, F(15), "bold")).pack(side="left")
        tk.Label(head, text=f"　已解锁 {len(unlocked)} / {len(ACHIEVEMENTS)}",
                 bg=C["window"], fg=C["dimmer"],
                 font=(FONT_UI, F(12))).pack(side="left")
        close = tk.Label(head, text="✕", bg=C["window"], fg=C["dimmer"],
                         font=(FONT_UI, F(12)), cursor="hand2")
        close.pack(side="right")
        close.bind("<Button-1>", lambda e: self.destroy())

        make_draggable(self, head)

        tk.Frame(body, bg=C["hairline"], height=1).pack(fill="x", pady=(0, S(6)))

        for key, title, desc, _cond, field, target in ACHIEVEMENTS:
            row = tk.Frame(body, bg=C["window"])
            row.pack(fill="x", pady=S(5))
            done = key in unlocked
            badge = "🏆" if done else "○"
            tk.Label(row, text=badge, bg=C["window"],
                     fg=C["accent"] if done else C["dimmer"],
                     font=(FONT_UI, F(14))).pack(side="left", padx=(0, S(10)))
            col = tk.Frame(row, bg=C["window"])
            col.pack(side="left", fill="x", expand=True)
            tk.Label(col, text=title, bg=C["window"],
                     fg=C["text"] if done else C["dim"],
                     font=(FONT_UI, F(12), "bold" if done else "normal"),
                     anchor="w").pack(fill="x")
            tk.Label(col, text=desc, bg=C["window"], fg=C["dimmer"],
                     font=(FONT_UI, F(11)), anchor="w").pack(fill="x")

            cur = int(data.get(field, 0) or 0)
            if done:
                state, color = "已解锁", C["accent"]
            else:
                state = f"{min(cur, target)} / {target}"
                color = C["dimmer"]
            tk.Label(row, text=state, bg=C["window"], fg=color,
                     font=(FONT_UI, F(11))).pack(side="right", padx=(S(10), 0))

        foot = tk.Frame(body, bg=C["window"])
        foot.pack(fill="x", pady=(S(12), 0))
        tk.Label(foot, text="数据只存在本机 stats.json，不联网", bg=C["window"],
                 fg=C["dimmer"], font=(FONT_UI, F(11))).pack(side="left")

        self.update_idletasks()
        w = max(S(420), self.winfo_reqwidth())
        h = self.winfo_reqheight()
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 3}")
        self.deiconify()
        self.lift()
        remember_position(self, self.app, "achievements")
        self.bind("<Escape>", lambda e: self.destroy())
        self.after(30, lambda: apply_popup_chrome(self))
        self.after(60, lambda: set_rounded_region(self, S(12)))


    def refresh(self) -> None:
        """数据变了就按当前统计重建这个窗口（位置由 remember_position 保留）。"""
        try:
            master, app = self.master, self.app
            self.destroy()
        except Exception:
            return
        try:
            AchievementsWindow(master, app)
        except Exception:
            pass

class HotkeyWindow(tk.Toplevel):
    """快捷键录入：点一行，按下新组合即可。"""

    ROLES = (("hotkey", "截图并提问"), ("fullscreen_hotkey", "全屏截图"),
             ("attach_hotkey", "追加截图"), ("save_hotkey", "保存当前截图"),
             ("quit_hotkey", "退出程序"))

    def __init__(self, master, app):
        super().__init__(master)
        self.app = app
        self.cfg = app.cfg
        self._capturing = None
        self.withdraw()
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.configure(bg=C["window"])

        body = tk.Frame(self, bg=C["window"])
        body.pack(fill="both", expand=True, padx=S(20), pady=(S(14), S(14)))

        head = tk.Frame(body, bg=C["window"])
        head.pack(fill="x", pady=(0, S(6)))
        tk.Label(head, text="快捷键", bg=C["window"], fg=C["text"],
                 font=(FONT_UI, F(15), "bold")).pack(side="left")
        close = tk.Label(head, text="✕", bg=C["window"], fg=C["dimmer"],
                         font=(FONT_UI, F(12)), cursor="hand2")
        close.pack(side="right")
        close.bind("<Button-1>", lambda e: self.destroy())

        make_draggable(self, head)

        tk.Label(body, text="点一行，然后按下新组合（至少一个 Ctrl/Alt/Shift）。",
                 bg=C["window"], fg=C["dimmer"],
                 font=(FONT_UI, F(11))).pack(anchor="w", pady=(0, S(8)))

        self.rows = {}
        for key, label in self.ROLES:
            row = tk.Frame(body, bg=C["window"])
            row.pack(fill="x", pady=S(3))
            tk.Label(row, text=label, bg=C["window"], fg=C["dim"],
                     font=(FONT_UI, F(12))).pack(side="left")
            val = PillButton(row, str(self.cfg.get(key, "")), lambda k=key: self._start_capture(k),
                             bg=C["panel2"], hover=C["hover"], fg=C["dim"],
                             font=(FONT_UI, F(11)), padx=S(12), height=S(28),
                             radius=S(14), min_width=S(160))
            val.pack(side="right")
            self.rows[key] = val

        tk.Label(body, text="改动立即生效，会写入 config.json。", bg=C["window"],
                 fg=C["dimmer"], font=(FONT_UI, F(10))).pack(anchor="w",
                                                             pady=(S(8), 0))

        self.update_idletasks()
        w = max(S(400), self.winfo_reqwidth())
        h = self.winfo_reqheight()
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 3}")
        self.deiconify()
        self.lift()
        remember_position(self, self.app, "hotkeys")
        self.bind("<KeyPress>", self._on_key)
        self.bind("<Escape>", lambda e: self._cancel_capture())
        self.after(30, lambda: apply_popup_chrome(self))
        self.after(60, lambda: set_rounded_region(self, S(12)))

    def _start_capture(self, key: str) -> None:
        self._capturing = key
        for k, btn in self.rows.items():
            btn.itemconfigure(btn._text, text="按下新组合…" if k == key
                              else str(self.cfg.get(k, "")))
        try:
            self.focus_force()
            self.grab_set()
        except tk.TclError:
            pass

    def _cancel_capture(self) -> None:
        self._capturing = None
        for k, btn in self.rows.items():
            try:
                btn.itemconfigure(btn._text, text=str(self.cfg.get(k, "")))
            except tk.TclError:
                pass
        try:
            self.grab_release()
        except tk.TclError:
            pass

    def _on_key(self, event) -> None:
        if not self._capturing:
            return
        name = (event.keysym or "").lower()
        if name in ("control_l", "control_r", "alt_l", "alt_r", "shift_l",
                    "shift_r", "super_l", "super_r", "win_l", "win_r"):
            return
        parts = []
        if event.state & 0x4:
            parts.append("ctrl")
        if event.state & 0x20000:
            parts.append("alt")
        if event.state & 0x1:
            parts.append("shift")
        if not parts:
            self.app.toast("至少要搭配 Ctrl / Alt / Shift")
            return
        if name in ("escape",):
            self._cancel_capture()
            return
        key = name if len(name) == 1 or name.startswith("f") else name
        if name == "space":
            key = "space"
        elif name == "return":
            key = "enter"
        spec = "+".join(parts + [key])
        try:
            parse_hotkey(spec)
        except ValueError:
            self.app.toast("这个组合不支持，换一个")
            return
        self.cfg[self._capturing] = spec
        save_config(self.cfg)
        self._capturing = None
        try:
            self.grab_release()
        except tk.TclError:
            pass
        for k, btn in self.rows.items():
            btn.itemconfigure(btn._text, text=str(self.cfg.get(k, "")))
        self.app.rebind_hotkeys()


class PresetWindow(tk.Toplevel):
    """编辑提问条上的预设问题。"""

    def __init__(self, master, app, on_change=None):
        super().__init__(master)
        self.app = app
        self.cfg = app.cfg
        self.on_change = on_change
        self.withdraw()
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.configure(bg=C["window"])

        body = tk.Frame(self, bg=C["window"])
        body.pack(fill="both", expand=True, padx=S(20), pady=(S(14), S(14)))

        head = tk.Frame(body, bg=C["window"])
        head.pack(fill="x", pady=(0, S(8)))
        tk.Label(head, text="预设问题", bg=C["window"], fg=C["text"],
                 font=(FONT_UI, F(15), "bold")).pack(side="left")
        close = tk.Label(head, text="✕", bg=C["window"], fg=C["dimmer"],
                         font=(FONT_UI, F(12)), cursor="hand2")
        close.pack(side="right")
        close.bind("<Button-1>", lambda e: self.destroy())

        make_draggable(self, head)

        tk.Label(body, text="这些文字会显示成提问条上的快捷按钮，点击即用。",
                 bg=C["window"], fg=C["dimmer"],
                 font=(FONT_UI, F(11))).pack(anchor="w", pady=(0, S(8)))

        self.list_box = tk.Frame(body, bg=C["window"])
        self.list_box.pack(fill="x")

        add_row = tk.Frame(body, bg=C["window"])
        add_row.pack(fill="x", pady=(S(10), 0))
        self.entry = tk.Entry(add_row, bg=C["panel2"], fg=C["text"], bd=0,
                              highlightthickness=0, insertbackground=C["text"],
                              font=(FONT_UI, F(12)))
        self.entry.pack(side="left", fill="x", expand=True, ipady=S(6),
                        padx=(0, S(8)))
        self.entry.bind("<Return>", lambda e: self._add())
        PillButton(add_row, "添加", self._add, bg=C["accent_soft"],
                   hover="#dfe6ff", fg=C["accent"], font=(FONT_UI, F(11)),
                   padx=S(14), height=S(28), radius=S(14)).pack(side="right")

        self._render()

        self.update_idletasks()
        w = max(S(420), self.winfo_reqwidth())
        h = self.winfo_reqheight()
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 3}")
        self.deiconify()
        self.lift()
        remember_position(self, self.app, "presets")
        self.bind("<Escape>", lambda e: self.destroy())
        self.after(30, lambda: apply_popup_chrome(self))
        self.after(60, lambda: set_rounded_region(self, S(12)))

    def _presets(self) -> list:
        return [p for p in (self.cfg.get("ask_presets") or []) if p]

    def _render(self) -> None:
        for child in self.list_box.winfo_children():
            child.destroy()
        presets = self._presets()
        if not presets:
            tk.Label(self.list_box, text="（还没有预设）", bg=C["window"],
                     fg=C["dimmer"], font=(FONT_UI, F(11))).pack(anchor="w",
                                                                 pady=S(4))
        for i, text in enumerate(presets):
            row = tk.Frame(self.list_box, bg=C["window"])
            row.pack(fill="x", pady=S(2))
            tk.Label(row, text=text, bg=C["window"], fg=C["dim"],
                     font=(FONT_UI, F(12)), anchor="w").pack(side="left")
            kill = tk.Label(row, text="✕", bg=C["window"], fg=C["dimmer"],
                            font=(FONT_UI, F(11)), cursor="hand2")
            kill.pack(side="right")
            kill.bind("<Button-1>", lambda e, idx=i: self._remove(idx))

    def _notify(self) -> None:
        try:
            if self.on_change:
                self.on_change()
        except Exception:
            pass

    def _persist(self) -> None:
        save_config(self.cfg)
        self._render()

    def _add(self) -> None:
        text = self.entry.get().strip()
        if not text:
            return
        presets = self._presets()
        if text in presets:
            self.app.toast("这个预设已经有了")
            return
        if len(presets) >= 10:
            self.app.toast("最多 10 个预设")
            return
        presets.append(text)
        self.cfg["ask_presets"] = presets
        self.entry.delete(0, "end")
        self._persist()
        self._notify()
        self.app.toast("已添加预设")

    def _remove(self, idx: int) -> None:
        presets = self._presets()
        if 0 <= idx < len(presets):
            presets.pop(idx)
            self.cfg["ask_presets"] = presets
            self._persist()
            self._notify()

