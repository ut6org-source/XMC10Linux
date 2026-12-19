#!/usr/bin/env python3
"""メモ用テキストエディタ (専用メモ機風の見た目)。

白背景に黒文字、編集領域は画面いっぱい、明朝の本文、下部に黒いステータスバー
(ファイル名 / 文字数 / IME状態 / バッテリー / 時刻)。
メニューもツールバーもなし。起動即書ける。自動保存。
キー: Ctrl+S 保存 / Ctrl+N 新規 / Ctrl+O ファイル一覧 / Ctrl+F 検索 /
      F11 全画面 / Ctrl+± 文字サイズ / Ctrl+Q 終了
"""
import ctypes
import datetime
import json
import os
import re
import subprocess
import sys
import tkinter as tk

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
    def __init__(self, root, path=None):
        self.root = root
        self.path = path
        self.settings = load_settings()
        self.font_size = int(self.settings.get("font_size", 20))
        self.dirty = False
        self._fullscreen = False
        self._overlay = None

        root.title("メモ")
        root.geometry("1280x768")
        root.configure(bg=PAPER)
        # タイトルバーを消すため、まずDOCKタイプで出す (ランチャーと同じ方式)。
        # 表示後にNORMALへ戻すと装飾なしのままウィンドウ一覧に出る。
        root.withdraw()

        # ---- 黒ステータスバー (先にpackしないと本文に押し出される) ----
        bar = tk.Frame(root, bg=BAR_BG, height=30)
        bar.pack(fill="x", side="bottom")
        bar.pack_propagate(False)
        self.bar_left = tk.Label(bar, font=(UI_FONT, 11), bg=BAR_BG,
                                 fg=BAR_FG, anchor="w", padx=14)
        self.bar_left.pack(side="left", fill="y")
        self.bar_right = tk.Label(bar, font=(UI_FONT, 11), bg=BAR_BG,
                                  fg=BAR_FG, anchor="e", padx=14)
        self.bar_right.pack(side="right", fill="y")
        self.bar_mid = tk.Label(bar, font=(UI_FONT, 11), bg=BAR_BG,
                                fg=BAR_FG, anchor="center")
        self.bar_mid.pack(side="left", fill="both", expand=True)

        # ---- 本文 ----
        self.text = tk.Text(
            root, font=(BODY_FONT, self.font_size),
            bg=PAPER, fg=INK, insertbackground=INK, insertwidth=2,
            insertontime=530, insertofftime=530,
            selectbackground=INK, selectforeground=PAPER,
            wrap="word", undo=True, padx=16, pady=14,
            spacing1=7, spacing3=7, relief="flat", bd=0,
            highlightthickness=0)
        self.text.pack(fill="both", expand=True)

        if path and os.path.exists(path):
            with open(path, encoding="utf-8", errors="replace") as f:
                self.text.insert("1.0", f.read())
            self.text.mark_set("insert", "end")
        self.text.edit_reset()
        self.text.bind("<<Modified>>", self.on_modified)
        self.text.bind("<KeyRelease>", lambda e: self.update_status())

        for seq, fn in [("<Control-s>", self.save), ("<Control-n>", self.new),
                        ("<Control-o>", self.open_list),
                        ("<Control-f>", self.show_find),
                        ("<Control-q>", self.quit), ("<F11>", self.toggle_full),
                        ("<Control-plus>", lambda: self.zoom(1)),
                        ("<Control-equal>", lambda: self.zoom(1)),
                        ("<Control-minus>", lambda: self.zoom(-1))]:
            root.bind(seq, lambda e, f=fn: (f(), "break")[1])
        root.protocol("WM_DELETE_WINDOW", self.quit)

        self.update_status()
        self.root.after(3000, self.autosave)
        self.root.after(1000, self._tick_bar)

        # 作業領域いっぱいに、装飾なしで出す
        root.update_idletasks()
        self._set_window_type("_NET_WM_WINDOW_TYPE_DOCK")
        self._place_workarea()
        root.deiconify()
        root.after(800, self._restore_normal_type)
        self.text.focus_set()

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
        return 0, 0, self.root.winfo_screenwidth(), \
            self.root.winfo_screenheight()

    def _place_workarea(self):
        x, y, w, h = self._workarea()
        self.root.geometry(f"{w}x{h}+{x}+{y}")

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
        if getattr(self, "_client_wid", None) is None:
            x, dpy = self._x11()
            root = ctypes.c_ulong()
            parent = ctypes.c_ulong()
            children = ctypes.POINTER(ctypes.c_ulong)()
            n = ctypes.c_uint()
            x.XQueryTree(ctypes.c_void_p(dpy),
                         ctypes.c_ulong(self.root.winfo_id()),
                         ctypes.byref(root), ctypes.byref(parent),
                         ctypes.byref(children), ctypes.byref(n))
            self._client_wid = parent.value or self.root.winfo_id()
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
        except Exception:
            pass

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
        except Exception:
            pass
        self.text.focus_set()

    def toggle_full(self):
        self._fullscreen = not self._fullscreen
        self.root.attributes("-fullscreen", self._fullscreen)
        if not self._fullscreen:
            self._place_workarea()
        self.text.focus_set()

    # ---------- 保存 ----------
    def ensure_path(self):
        if not self.path:
            os.makedirs(MEMO_DIR, exist_ok=True)
            name = datetime.datetime.now().strftime("%Y%m%d-%H%M%S.txt")
            self.path = os.path.join(MEMO_DIR, name)
        return self.path

    def on_modified(self, _=None):
        if self.text.edit_modified():
            self.dirty = True
            self.text.edit_modified(False)
            self.update_status()

    def content(self):
        return self.text.get("1.0", "end-1c")

    def write(self):
        p = self.ensure_path()
        os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(self.content())
        os.replace(tmp, p)
        self.dirty = False

    def autosave(self):
        if self.dirty and self.content().strip():
            try:
                self.write()
            except OSError:
                pass
            self.update_status()
        self.root.after(3000, self.autosave)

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
        self.text.delete("1.0", "end")
        self.text.edit_reset()
        self.path = None
        self.dirty = False
        self.update_status()
        self.text.focus_set()

    def load(self, path):
        self._flush()
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                data = f.read()
        except OSError:
            return
        self.text.delete("1.0", "end")
        self.text.insert("1.0", data)
        self.text.edit_reset()
        self.text.mark_set("insert", "1.0")
        self.path = path
        self.dirty = False
        self.update_status()
        self.text.focus_set()

    def quit(self):
        self._flush()
        self.root.destroy()

    def zoom(self, d):
        self.font_size = max(12, min(36, self.font_size + d))
        self.text.configure(font=(BODY_FONT, self.font_size))
        self.settings["font_size"] = self.font_size
        save_settings(self.settings)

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

        frame = tk.Frame(self.root, bg=PAPER, bd=2, relief="solid",
                         highlightbackground=INK, highlightthickness=1)
        frame.place(relx=0.5, rely=0.5, anchor="center",
                    width=640, height=520)
        tk.Label(frame, text="ファイル一覧", font=(UI_FONT, 13, "bold"),
                 bg=BAR_BG, fg=BAR_FG, anchor="w", padx=12,
                 pady=6).pack(fill="x")
        lb = tk.Listbox(frame, font=(UI_FONT, 13), bg=PAPER, fg=INK,
                        selectbackground=INK, selectforeground=PAPER,
                        relief="flat", bd=0, highlightthickness=0,
                        activestyle="none")
        lb.pack(fill="both", expand=True, padx=10, pady=8)
        for mtime, name, _p in files:
            when = datetime.datetime.fromtimestamp(mtime)
            lb.insert("end", f"{name}    {when:%Y/%m/%d %H:%M}")
        if files:
            lb.selection_set(0)
            lb.activate(0)
        tk.Label(frame, text="Enter 開く    Esc 閉じる",
                 font=(UI_FONT, 10), bg=PAPER, fg=DIM,
                 anchor="w", padx=12, pady=5).pack(fill="x")

        def choose(_e=None):
            sel = lb.curselection()
            if sel and files:
                path = files[sel[0]][2]
                self._close_overlay()
                self.load(path)
            return "break"

        lb.bind("<Return>", choose)
        lb.bind("<Double-Button-1>", choose)
        lb.bind("<Escape>", lambda e: (self._close_overlay(), "break")[1])
        self._overlay = frame
        lb.focus_set()

    # ---------- 検索 (Ctrl+F) ----------
    def show_find(self):
        if self._overlay:
            self._close_overlay()
        frame = tk.Frame(self.root, bg=PAPER, bd=2, relief="solid",
                         highlightbackground=INK, highlightthickness=1)
        frame.place(relx=0.5, rely=1.0, anchor="s", y=-44,
                    width=520, height=52)
        tk.Label(frame, text="検索", font=(UI_FONT, 12, "bold"),
                 bg=BAR_BG, fg=BAR_FG, padx=12).pack(side="left",
                                                     fill="y")
        entry = tk.Entry(frame, font=(UI_FONT, 14), bg=PAPER, fg=INK,
                         insertbackground=INK, relief="flat", bd=0,
                         highlightthickness=0)
        entry.pack(side="left", fill="both", expand=True, padx=10)

        def find_next(_e=None):
            q = entry.get()
            if q:
                pos = self.text.search(q, "insert+1c", stopindex="end") or \
                    self.text.search(q, "1.0", stopindex="end")
                if pos:
                    self.text.mark_set("insert", pos)
                    self.text.tag_remove("sel", "1.0", "end")
                    self.text.tag_add("sel", pos, f"{pos}+{len(q)}c")
                    self.text.see(pos)
            return "break"

        entry.bind("<Return>", find_next)
        entry.bind("<Escape>",
                   lambda e: (self._close_overlay(), "break")[1])
        self._overlay = frame
        entry.focus_set()

    def _close_overlay(self):
        if self._overlay:
            self._overlay.destroy()
            self._overlay = None
        self.text.focus_set()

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
        self.bar_left.configure(text=f"{name}  {state}")
        self.bar_mid.configure(text=f"{chars}文字  {lines}行")
        self._update_bar_right()
        self.root.title(f"メモ - {name}")

    def _update_bar_right(self):
        clock = datetime.datetime.now().strftime("%H:%M")
        parts = [p for p in (self._ime_state(), self._battery(), clock)
                 if p]
        self.bar_right.configure(text="   ".join(parts))

    def _tick_bar(self):
        self._update_bar_right()
        self.root.after(1000, self._tick_bar)


if __name__ == "__main__":
    root = tk.Tk()
    Memo(root, sys.argv[1] if len(sys.argv) > 1 else None)
    root.mainloop()
