#!/usr/bin/env python3
"""メモ用テキストエディタ (専用メモ機風の見た目、GTK3版)。

白背景に黒文字、編集領域は画面いっぱい、明朝の本文、下部に黒いステータスバー
(ファイル名 / 文字数 / IME状態 / バッテリー / 時刻)。
メニューもツールバーもなし。起動即書ける。自動保存。

GTK3 + fcitx5のIMモジュールを使うので、漢字変換中の文字列が
カーソル位置に下線付きでインライン表示される (Tk版はXIM経由のため
候補ポップアップ側にしか出せなかった。Tk版は memo-tk.py に残してある)。
依存: python3-gi, gir1.2-gtk-3.0, fcitx5-frontend-gtk3
キー: Ctrl+S 保存 / Ctrl+N 新規 / Ctrl+O ファイル一覧 / Ctrl+F 検索 /
      Ctrl+Z 取り消し / Ctrl+Shift+Z やり直し /
      F11 全画面 / Ctrl+± 文字サイズ / Ctrl+Q 終了
"""
import ctypes
import datetime
import json
import os
import re
import subprocess
import sys
import time

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gtk, Gdk, GLib  # noqa: E402

MEMO_DIR = os.path.expanduser("~/memo")
SETTINGS = os.path.expanduser("~/.config/memo-editor/settings.json")

BODY_FONT = "Noto Serif CJK JP"      # 明朝
UI_FONT = "Noto Sans CJK JP"         # ゴシック (ステータスバー等)
PAPER = "#fdfdf9"                    # 白地
INK = "#111111"                      # 黒文字
DIM = "#8a8a82"
BAR_BG = "#111111"                   # 黒ステータスバー
BAR_FG = "#f5f5f0"


def load_settings():
    try:
        with open(SETTINGS, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_settings(data):
    try:
        os.makedirs(os.path.dirname(SETTINGS), exist_ok=True)
        with open(SETTINGS, "w", encoding="utf-8") as f:
            json.dump(data, f)
    except OSError:
        pass


class Memo:
    def __init__(self, path=None):
        self.path = path
        self.settings = load_settings()
        self.font_size = int(self.settings.get("font_size", 20))
        self.dirty = False
        self._fullscreen = False
        self._overlay = None
        self._undo_stack = []
        self._redo_stack = []
        self._undo_timer = None
        self._applying_undo = False

        self.win = Gtk.Window(title="メモ")
        self.win.set_default_size(1280, 768)
        self.win.connect("delete-event", self._on_delete)
        self.win.connect("key-press-event", self._on_key)

        self._css = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), self._css,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self._load_css()

        root_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.win.add(root_box)

        # ---- 本文 ----
        self.buffer = Gtk.TextBuffer()
        self.text = Gtk.TextView(buffer=self.buffer)
        self.text.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.text.set_left_margin(16)
        self.text.set_right_margin(16)
        self.text.set_top_margin(14)
        self.text.set_bottom_margin(14)
        self.text.set_pixels_above_lines(7)
        self.text.set_pixels_below_lines(7)
        self.text.set_accepts_tab(True)

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.AUTOMATIC,
                          Gtk.PolicyType.AUTOMATIC)
        scroll.add(self.text)

        self._overlay_host = Gtk.Overlay()
        self._overlay_host.add(scroll)
        root_box.pack_start(self._overlay_host, True, True, 0)

        # ---- 黒ステータスバー ----
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        bar.get_style_context().add_class("memo-bar")
        bar.set_size_request(-1, 30)
        self.bar_left = Gtk.Label(xalign=0)
        self.bar_left.set_margin_start(14)
        self.bar_mid = Gtk.Label(xalign=0.5)
        self.bar_right = Gtk.Label(xalign=1)
        self.bar_right.set_margin_end(14)
        for lbl in (self.bar_left, self.bar_mid, self.bar_right):
            lbl.get_style_context().add_class("memo-bar-label")
        bar.pack_start(self.bar_left, False, False, 0)
        bar.pack_start(self.bar_mid, True, True, 0)
        bar.pack_start(self.bar_right, False, False, 0)
        root_box.pack_start(bar, False, False, 0)

        if path and os.path.exists(path):
            with open(path, encoding="utf-8", errors="replace") as f:
                self.buffer.set_text(f.read())
            self.buffer.place_cursor(self.buffer.get_end_iter())
        self._reset_undo()
        self.buffer.connect("changed", self._on_changed)

        self.update_status()
        GLib.timeout_add(3000, self._autosave_tick)
        GLib.timeout_add(1000, self._tick_bar)

        # タイトルバーを消すため、まずDOCKタイプで出す (ランチャーと同じ方式)。
        # 表示後にNORMALへ戻すと装飾なしのままウィンドウ一覧に出る。
        self.win.set_type_hint(Gdk.WindowTypeHint.DOCK)
        self._place_workarea()
        self.win.show_all()
        GLib.timeout_add(800, self._restore_normal_type)
        self.text.grab_focus()

    # ---------- 見た目 ----------
    def _load_css(self):
        css = f"""
        window {{ background-color: {PAPER}; }}
        textview, textview text {{
            background-color: {PAPER};
            color: {INK};
            caret-color: {INK};
            font-family: "{BODY_FONT}";
            font-size: {self.font_size}pt;
        }}
        textview text:selected {{
            background-color: {INK};
            color: {PAPER};
        }}
        .memo-bar {{ background-color: {BAR_BG}; }}
        .memo-bar-label {{
            color: {BAR_FG};
            font-family: "{UI_FONT}";
            font-size: 11pt;
        }}
        .memo-panel {{
            background-color: {PAPER};
            border: 2px solid {INK};
        }}
        .memo-panel-title {{
            background-color: {BAR_BG};
            color: {BAR_FG};
            font-family: "{UI_FONT}";
            font-size: 13pt;
            font-weight: bold;
            padding: 6px 12px;
        }}
        .memo-panel-hint {{
            color: {DIM};
            font-family: "{UI_FONT}";
            font-size: 10pt;
            padding: 5px 12px;
        }}
        list.memo-files {{ background-color: {PAPER}; }}
        list.memo-files row {{
            color: {INK};
            font-family: "{UI_FONT}";
            font-size: 13pt;
            padding: 4px 8px;
        }}
        list.memo-files row:selected {{
            background-color: {INK};
            color: {PAPER};
        }}
        entry.memo-find {{
            background-color: {PAPER};
            color: {INK};
            caret-color: {INK};
            border: none;
            box-shadow: none;
            font-family: "{UI_FONT}";
            font-size: 14pt;
        }}
        scrollbar {{ background-color: {PAPER}; border: none; }}
        scrollbar slider {{
            background-color: #c9c9c0;
            border-radius: 0;
            min-width: 8px;
            min-height: 8px;
        }}
        """
        self._css.load_from_data(css.encode())

    # ---------- 配置・装飾なし ----------
    def _workarea(self):
        try:
            out = subprocess.run(["xprop", "-root", "_NET_WORKAREA"],
                                 capture_output=True, text=True,
                                 timeout=2).stdout
            nums = [int(n) for n in
                    re.findall(r"\d+", out.split("=", 1)[1])]
            if len(nums) >= 4 and nums[2] > 0 and nums[3] > 0:
                return nums[:4]
        except Exception:
            pass
        screen = Gdk.Screen.get_default()
        return 0, 0, screen.get_width(), screen.get_height()

    def _place_workarea(self):
        x, y, w, h = self._workarea()
        self.win.move(x, y)
        self.win.resize(w, h)

    def _x11(self):
        if getattr(self, "_xlib", None) is None:
            x = ctypes.CDLL("libX11.so.6")
            x.XOpenDisplay.restype = ctypes.c_void_p
            self._xlib = x
            self._dpy = x.XOpenDisplay(None)
        return self._xlib, self._dpy

    def _atom(self, name):
        x, dpy = self._x11()
        return x.XInternAtom(ctypes.c_void_p(dpy), name.encode(), False)

    def _client_id(self):
        # GTKのトップレベルXIDがそのままクライアントウィンドウ
        # (Tkの内側ウィンドウの親、とは違う。親はxfwm4のフレーム)。
        if getattr(self, "_client_wid", None) is None:
            gdk_win = self.win.get_window()
            self._client_wid = gdk_win.get_xid() if gdk_win else 0
        return self._client_wid

    def _set_window_type(self, type_name):
        try:
            x, dpy = self._x11()
            atom = ctypes.c_ulong(self._atom(type_name))
            x.XChangeProperty(
                ctypes.c_void_p(dpy), ctypes.c_ulong(self._client_id()),
                ctypes.c_ulong(self._atom("_NET_WM_WINDOW_TYPE")),
                ctypes.c_ulong(self._atom("ATOM")), 32, 0,
                ctypes.byref(atom), 1)
            x.XFlush(ctypes.c_void_p(dpy))
        except Exception as e:
            print("set_window_type failed:", e, file=sys.stderr)

    def _restore_normal_type(self):
        try:
            self._set_window_type("_NET_WM_WINDOW_TYPE_NORMAL")
            x, dpy = self._x11()
            root = x.XDefaultRootWindow(ctypes.c_void_p(dpy))

            class XClientMessageEvent(ctypes.Structure):
                _fields_ = [("type", ctypes.c_int),
                            ("serial", ctypes.c_ulong),
                            ("send_event", ctypes.c_int),
                            ("display", ctypes.c_void_p),
                            ("window", ctypes.c_ulong),
                            ("message_type", ctypes.c_ulong),
                            ("format", ctypes.c_int),
                            ("data", ctypes.c_long * 5)]

            class XEvent(ctypes.Union):
                _fields_ = [("xclient", XClientMessageEvent),
                            ("pad", ctypes.c_long * 24)]

            for name in ("_NET_WM_STATE_SKIP_TASKBAR",
                         "_NET_WM_STATE_SKIP_PAGER",
                         "_NET_WM_STATE_STICKY"):
                ev = XEvent()
                ev.xclient.type = 33
                ev.xclient.window = self._client_id()
                ev.xclient.message_type = self._atom("_NET_WM_STATE")
                ev.xclient.format = 32
                ev.xclient.data[0] = 0  # REMOVE
                ev.xclient.data[1] = self._atom(name)
                ev.xclient.data[3] = 1
                x.XSendEvent(ctypes.c_void_p(dpy), ctypes.c_ulong(root),
                             False, ctypes.c_long(0x180000),
                             ctypes.byref(ev))
            x.XFlush(ctypes.c_void_p(dpy))
        except Exception as e:
            print("restore_normal_type failed:", e, file=sys.stderr)
        self.text.grab_focus()
        return False

    def toggle_full(self):
        self._fullscreen = not self._fullscreen
        if self._fullscreen:
            self.win.fullscreen()
        else:
            self.win.unfullscreen()
            GLib.timeout_add(100, lambda: (self._place_workarea(),
                                           False)[1])
        self.text.grab_focus()

    # ---------- キー ----------
    def _on_key(self, _win, event):
        ctrl = bool(event.state & Gdk.ModifierType.CONTROL_MASK)
        shift = bool(event.state & Gdk.ModifierType.SHIFT_MASK)
        key = Gdk.keyval_name(event.keyval) or ""
        if key == "F11":
            self.toggle_full()
            return True
        if not ctrl:
            return False
        k = key.lower()
        if k == "s":
            self.save()
        elif k == "n":
            self.new()
        elif k == "o":
            self.open_list()
        elif k == "f":
            self.show_find()
        elif k == "q":
            self.quit()
        elif k == "z" and shift:
            self.redo()
        elif k == "z":
            self.undo()
        elif k == "y":
            self.redo()
        elif key in ("plus", "equal", "KP_Add"):
            self.zoom(1)
        elif key in ("minus", "KP_Subtract"):
            self.zoom(-1)
        else:
            return False
        return True

    # ---------- 保存 ----------
    def ensure_path(self):
        if not self.path:
            os.makedirs(MEMO_DIR, exist_ok=True)
            name = datetime.datetime.now().strftime("%Y%m%d-%H%M%S.txt")
            self.path = os.path.join(MEMO_DIR, name)
        return self.path

    def content(self):
        return self.buffer.get_text(self.buffer.get_start_iter(),
                                    self.buffer.get_end_iter(), False)

    def _on_changed(self, _buf):
        if not self._applying_undo:
            self.dirty = True
            self._schedule_undo_snapshot()
        self.update_status()

    def write(self):
        p = self.ensure_path()
        os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(self.content())
        os.replace(tmp, p)
        self.dirty = False

    def _autosave_tick(self):
        if self.dirty and self.content().strip():
            try:
                self.write()
            except OSError:
                pass
            self.update_status()
        return True

    def save(self):
        if self.content().strip() or self.path:
            try:
                self.write()
            except OSError:
                pass
        self.update_status()

    def _flush(self):
        if self.dirty and self.content().strip():
            try:
                self.write()
            except OSError:
                pass

    def new(self):
        self._flush()
        self._close_overlay()
        self._set_content("")
        self.path = None
        self.dirty = False
        self.update_status()
        self.text.grab_focus()

    def load(self, path):
        self._flush()
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                data = f.read()
        except OSError:
            return
        self._set_content(data)
        self.buffer.place_cursor(self.buffer.get_start_iter())
        self.path = path
        self.dirty = False
        self.update_status()
        self.text.grab_focus()

    def _set_content(self, data):
        self._applying_undo = True
        self.buffer.set_text(data)
        self._applying_undo = False
        self._reset_undo()

    def quit(self):
        self._flush()
        Gtk.main_quit()

    def _on_delete(self, _win, _event):
        self._flush()
        Gtk.main_quit()
        return False

    def zoom(self, d):
        self.font_size = max(12, min(36, self.font_size + d))
        self._load_css()
        self.settings["font_size"] = self.font_size
        save_settings(self.settings)

    # ---------- 取り消し (GTK3のTextBufferにundoが無いので自前) ----------
    def _reset_undo(self):
        self._undo_stack = [(self.content(), self._cursor_offset())]
        self._redo_stack = []

    def _cursor_offset(self):
        return self.buffer.get_property("cursor-position")

    def _schedule_undo_snapshot(self):
        if self._undo_timer:
            GLib.source_remove(self._undo_timer)
        self._undo_timer = GLib.timeout_add(800, self._undo_snapshot)

    def _undo_snapshot(self):
        self._undo_timer = None
        cur = self.content()
        if not self._undo_stack or self._undo_stack[-1][0] != cur:
            self._undo_stack.append((cur, self._cursor_offset()))
            if len(self._undo_stack) > 100:
                self._undo_stack.pop(0)
            self._redo_stack = []
        return False

    def _apply_history(self, entry):
        text, offset = entry
        self._applying_undo = True
        self.buffer.set_text(text)
        it = self.buffer.get_iter_at_offset(
            min(offset, len(text)))
        self.buffer.place_cursor(it)
        self._applying_undo = False
        self.dirty = True
        self.update_status()
        self.text.grab_focus()

    def undo(self):
        if self._undo_timer:
            GLib.source_remove(self._undo_timer)
            self._undo_timer = None
            self._undo_snapshot()
        if len(self._undo_stack) < 2:
            return
        self._redo_stack.append(self._undo_stack.pop())
        self._apply_history(self._undo_stack[-1])

    def redo(self):
        if not self._redo_stack:
            return
        entry = self._redo_stack.pop()
        self._undo_stack.append(entry)
        self._apply_history(entry)

    # ---------- ファイル一覧 (Ctrl+O) ----------
    def open_list(self):
        if self._overlay:
            self._close_overlay()
            return
        os.makedirs(MEMO_DIR, exist_ok=True)
        files = []
        for name in os.listdir(MEMO_DIR):
            p = os.path.join(MEMO_DIR, name)
            if os.path.isfile(p) and not name.endswith(".tmp"):
                files.append((os.path.getmtime(p), name, p))
        files.sort(reverse=True)

        frame = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        frame.get_style_context().add_class("memo-panel")
        frame.set_size_request(640, 520)
        frame.set_halign(Gtk.Align.CENTER)
        frame.set_valign(Gtk.Align.CENTER)
        title = Gtk.Label(label="ファイル一覧", xalign=0)
        title.get_style_context().add_class("memo-panel-title")
        frame.pack_start(title, False, False, 0)

        listbox = Gtk.ListBox()
        listbox.get_style_context().add_class("memo-files")
        for mtime, name, _p in files:
            when = datetime.datetime.fromtimestamp(mtime)
            row = Gtk.ListBoxRow()
            row.add(Gtk.Label(
                label=f"{name}    {when:%Y/%m/%d %H:%M}", xalign=0))
            listbox.add(row)
        if files:
            listbox.select_row(listbox.get_row_at_index(0))
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER,
                          Gtk.PolicyType.AUTOMATIC)
        scroll.add(listbox)
        frame.pack_start(scroll, True, True, 0)
        hint = Gtk.Label(label="Enter 開く    Esc 閉じる", xalign=0)
        hint.get_style_context().add_class("memo-panel-hint")
        frame.pack_start(hint, False, False, 0)

        def choose(_lb=None, row=None):
            row = row or listbox.get_selected_row()
            if row is not None and files:
                path = files[row.get_index()][2]
                self._close_overlay()
                self.load(path)
            return True

        listbox.connect("row-activated", choose)

        def on_key(_w, event):
            key = Gdk.keyval_name(event.keyval)
            if key == "Escape":
                self._close_overlay()
                return True
            if key in ("Return", "KP_Enter"):
                return choose()
            return False

        listbox.connect("key-press-event", on_key)
        self._show_overlay(frame)
        listbox.grab_focus()

    # ---------- 検索 (Ctrl+F) ----------
    def show_find(self):
        if self._overlay:
            self._close_overlay()
        frame = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        frame.get_style_context().add_class("memo-panel")
        frame.set_size_request(520, 52)
        frame.set_halign(Gtk.Align.CENTER)
        frame.set_valign(Gtk.Align.END)
        frame.set_margin_bottom(14)
        title = Gtk.Label(label="検索")
        title.get_style_context().add_class("memo-panel-title")
        frame.pack_start(title, False, False, 0)
        entry = Gtk.Entry()
        entry.get_style_context().add_class("memo-find")
        entry.set_margin_start(10)
        entry.set_margin_end(10)
        frame.pack_start(entry, True, True, 0)

        def find_next(_e=None):
            q = entry.get_text()
            if q:
                text = self.content()
                start = self._cursor_offset() + 1
                pos = text.find(q, start)
                if pos < 0:
                    pos = text.find(q)
                if pos >= 0:
                    it = self.buffer.get_iter_at_offset(pos)
                    end = self.buffer.get_iter_at_offset(pos + len(q))
                    self.buffer.select_range(it, end)
                    self.text.scroll_to_iter(it, 0.1, False, 0, 0)
            return True

        def on_key(_w, event):
            key = Gdk.keyval_name(event.keyval)
            if key == "Escape":
                self._close_overlay()
                return True
            if key in ("Return", "KP_Enter"):
                return find_next()
            return False

        entry.connect("key-press-event", on_key)
        self._show_overlay(frame)
        entry.grab_focus()

    def _show_overlay(self, frame):
        self._overlay = frame
        self._overlay_host.add_overlay(frame)
        frame.show_all()

    def _close_overlay(self):
        if self._overlay:
            self._overlay.destroy()
            self._overlay = None
        self.text.grab_focus()

    # ---------- ステータスバー ----------
    def _ime_state(self):
        try:
            out = subprocess.run(["fcitx5-remote"], capture_output=True,
                                 text=True, timeout=1).stdout.strip()
            return "[あ]" if out == "2" else "[A]"
        except Exception:
            return "[A]"

    def _battery(self):
        base = "/sys/class/power_supply"
        try:
            for name in sorted(os.listdir(base)):
                if name.startswith("BAT"):
                    with open(os.path.join(base, name, "capacity")) as f:
                        cap = f.read().strip()
                    status = ""
                    try:
                        with open(os.path.join(base, name,
                                               "status")) as f:
                            if f.read().strip() == "Charging":
                                status = "+"
                    except OSError:
                            pass
                    return f"電池 {cap}%{status}"
        except OSError:
            pass
        return ""

    def update_status(self):
        c = self.content()
        chars = len(c.replace("\n", ""))
        lines = c.count("\n") + 1 if c else 0
        name = os.path.basename(self.path) if self.path else "新規メモ"
        state = "未保存" if self.dirty else "保存済み"
        self.bar_left.set_text(f"{name}  {state}")
        self.bar_mid.set_text(f"{chars}文字  {lines}行")
        self._update_bar_right()
        self.win.set_title(f"メモ - {name}")

    def _update_bar_right(self):
        clock = datetime.datetime.now().strftime("%H:%M")
        parts = [p for p in (self._ime_state(), self._battery(), clock)
                 if p]
        self.bar_right.set_text("   ".join(parts))

    def _tick_bar(self):
        self._update_bar_right()
        return True


if __name__ == "__main__":
    Memo(sys.argv[1] if len(sys.argv) > 1 else None)
    Gtk.main()
