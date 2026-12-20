#!/usr/bin/env python3
"""メニューランチャー (Xfce上で装飾なし・作業領域いっぱいに表示、F11で全画面切替)。

見た目: PC-98時代のメニューソフト の画面構成
  上段=ページタブ1-10 / 中央タイトル, 左=2列x10行=20個のアプリボタン,
  右=時計+カレンダー, 下段=ステータス行, 最下段=フッタ
操作: クリック / 矢印キー+Enter で起動, 数字キー1-0でページ切替,
      EscでSYSTEMをメイン画面下部にモーダル表示
      (6列x4段=24枠、空き枠は空ボタン、タイトルバーなし),
      F11で全画面切替, qで終了,
      右クリック / F2 / SYSTEMの「項目編集」で項目編集GUI
      (SYSTEM項目の右クリック/F2ではSYSTEMタブで開く),
      カレンダーは日付クリックで選択、◀▶で前月/翌月へ,
      時計クリック / 「時間設定」/ SYSTEMの「時計設定」で表示形式変更,
      祝日は内閣府CSVから自動取得して holidays.json にキャッシュ
      (オフライン時はキャッシュ、無ければ内蔵計算で表示),
      日付の右クリック / カレンダー下の「祝日登録」で手動登録・削除
設定: 同じフォルダの config.json (無ければ既定値). pages は最大10ページ,
      各ページ最大20項目 {"label": 表示名, "command": 起動コマンド}.
      clock は {"style": analog+digital|analog|digital,
      "hour24": bool, "seconds": bool, "date": bool}.
      holidays は手動登録した祝日 {"YYYY-MM-DD": 名前}
      (自動取得分で上書きされない)
"""
import csv
import ctypes
import datetime
import io
import json
import math
import os
import platform
import re
import signal
import subprocess
import sys
import threading
import tkinter as tk
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))


def pidfile_path():
    """パネルプラグインがトグル信号を送るための pid ファイル。"""
    base = os.environ.get("XDG_RUNTIME_DIR") or os.path.expanduser("~/.cache")
    return os.path.join(base, "xmc-launcher.pid")
TEAL = "#1f4a4c"
TEAL_D = "#17393b"
GREY = "#838686"
GREY_L = "#c9cbcb"
GREY_D = "#5f6262"
ORANGE = "#e07830"
FONT = ("Noto Sans CJK JP", 13)
FONT_S = ("Noto Sans CJK JP", 11)
FONT_B = ("Noto Sans CJK JP", 15, "bold")
SYSTEM_COLS = 6
SYSTEM_ROWS = 4
SYSTEM_SLOTS = SYSTEM_COLS * SYSTEM_ROWS  # 24枠 (空き枠は空ボタン)
FONT_HOLIDAY = ("Noto Sans CJK JP", 11, "bold")
HOLIDAY_RED = "#c03028"
# 元画面に合わせ、日曜・祝日セルは赤茶色の背景、土曜セルは青灰色の背景
HOLIDAY_BG = "#b05038"
HOLIDAY_BG_DIM = "#8a6a62"   # 前月/翌月の日曜・祝日
SATURDAY_BG = "#5a6a8a"
SATURDAY_BG_DIM = "#6a7078"  # 前月/翌月の土曜
# 内閣府「国民の祝日」CSV (公式)。Shift_JIS、1955年〜翌年分
HOLIDAY_CSV_URL = "https://www8.cao.go.jp/chosei/shukujitsu/syukujitsu.csv"
HOLIDAY_CACHE = os.path.join(HERE, "holidays.json")
HOLIDAY_FETCH_DAYS = 7  # キャッシュがこれより古ければ起動時に再取得

DEFAULT = {
    "title": "M E N U",
    "clock": {"style": "analog+digital", "hour24": False,
              "seconds": True, "date": True},
    "holidays": {},  # 手動登録 {"YYYY-MM-DD": 名前}
    "pages": [
        [
            {"label": "Webブラウザ", "command": "firefox"},
            {"label": "ファイル (Thunar)", "command": "thunar"},
            {"label": "ターミナル", "command": "xfce4-terminal"},
            {"label": "エディタ", "command": "mousepad"},
            {"label": "設定マネージャー", "command": "xfce4-settings-manager"},
            {"label": "タスクマネージャー", "command": "xfce4-taskmanager"},
            {"label": "電卓", "command": "gnome-calculator || galculator || xcalc"},
        ],
        [], [], [], [], [], [], [], [], [],
    ],
    "system": [
        {"label": "ファイル", "command": "thunar"},
        {"label": "エディタ", "command": "mousepad"},
        {"label": "環境設定", "command": "xfce4-settings-manager"},
        {"label": "画面設定", "command": "xfce4-display-settings"},
        {"label": "ネットワーク", "command": "nm-connection-editor"},
        {"label": "音量", "command": "pavucontrol"},
        {"label": "電源管理", "command": "xfce4-power-manager-settings"},
        {"label": "ソフトウェア", "command": "gnome-software || synaptic-pkexec"},
        {"label": "再起動", "command": "systemctl reboot"},
        {"label": "シャットダウン", "command": "systemctl poweroff"},
        {"label": "ログアウト", "command": "xfce4-session-logout"},
        {"label": "時計設定", "command": "__clock__"},
        {"label": "項目編集", "command": "__edit__"},
        {"label": "メニュー終了", "command": "__quit__"},
    ],
}


def load_config():
    path = os.path.join(HERE, "config.json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            cfg = json.load(f)
        for k, v in DEFAULT.items():
            cfg.setdefault(k, v)
        clock = dict(DEFAULT["clock"])
        if isinstance(cfg.get("clock"), dict):
            clock.update(cfg["clock"])
        if clock["style"] not in ("analog+digital", "analog", "digital"):
            clock["style"] = "analog+digital"
        cfg["clock"] = clock
        # 手動登録した祝日 {"YYYY-MM-DD": 名前} だけ残す
        manual = {}
        if isinstance(cfg.get("holidays"), dict):
            for k, v in cfg["holidays"].items():
                try:
                    d = datetime.date.fromisoformat(str(k))
                except ValueError:
                    continue
                if isinstance(v, str) and v.strip():
                    manual[d.isoformat()] = v.strip()
        cfg["holidays"] = manual
        # 旧configでも編集GUI/時計設定への入口を確保する
        for label, cmd in (("時計設定", "__clock__"),
                           ("項目編集", "__edit__")):
            if not any(i.get("command") == cmd for i in cfg["system"]):
                empty = next((i for i, it in enumerate(cfg["system"])
                              if not it.get("label")
                              and not it.get("command")), None)
                if empty is None:
                    cfg["system"].append({"label": label, "command": cmd})
                else:
                    cfg["system"][empty] = {"label": label, "command": cmd}
        # SYSTEMは6列x4段=24枠。空き枠は空ボタンとして表示し、
        # 編集GUIでその枠に項目を入れられるよう空項目で埋める
        while len(cfg["system"]) < SYSTEM_SLOTS:
            cfg["system"].append({"label": "", "command": ""})
        while len(cfg["pages"]) < 10:
            cfg["pages"].append([])
        return cfg
    cfg = json.loads(json.dumps(DEFAULT))
    while len(cfg["system"]) < SYSTEM_SLOTS:
        cfg["system"].append({"label": "", "command": ""})
    return cfg


def save_config_file(cfg):
    """config.jsonへ書く。前回分は config.json.bak に残す。"""
    path = os.path.join(HERE, "config.json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            old = f.read()
        with open(path + ".bak", "w", encoding="utf-8") as f:
            f.write(old)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, path)


# ---------- 祝日 (自動取得 + キャッシュ + 内蔵計算) ----------
def fetch_holidays():
    """内閣府CSVを取得して {YYYY-MM-DD: 名前} を返す。失敗時は例外。"""
    req = urllib.request.Request(
        HOLIDAY_CSV_URL,
        headers={"User-Agent": "xmc-launcher/1.0 (holiday calendar)"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        raw = resp.read()
    text = raw.decode("cp932")  # 内閣府CSVはShift_JIS
    holidays = {}
    for row in csv.reader(io.StringIO(text)):
        if len(row) < 2:
            continue
        m = re.fullmatch(r"(\d{4})/(\d{1,2})/(\d{1,2})", row[0].strip())
        name = row[1].strip()
        if not m or not name:
            continue
        try:
            d = datetime.date(int(m.group(1)), int(m.group(2)),
                              int(m.group(3)))
        except ValueError:
            continue
        holidays[d.isoformat()] = name
    # 中身が壊れていたらキャッシュを上書きしない
    if len(holidays) < 100 or \
            not any(k.startswith(str(datetime.date.today().year))
                    for k in holidays):
        raise ValueError("祝日CSVの内容が想定と違う")
    return holidays


def load_holiday_cache():
    """キャッシュ (holidays.json) を読む。戻り値 (取得日時文字列, dict)。"""
    try:
        with open(HOLIDAY_CACHE, encoding="utf-8") as f:
            data = json.load(f)
        holidays = {k: v for k, v in data.get("holidays", {}).items()
                    if isinstance(v, str) and v}
        return str(data.get("fetched", "")), holidays
    except Exception:
        return "", {}


def save_holiday_cache(holidays):
    data = {"fetched": datetime.datetime.now().isoformat(timespec="seconds"),
            "source": HOLIDAY_CSV_URL,
            "holidays": dict(sorted(holidays.items()))}
    tmp = HOLIDAY_CACHE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
        f.write("\n")
    os.replace(tmp, HOLIDAY_CACHE)
    return data["fetched"]


def _nth_weekday(year, month, weekday, n):
    """その月の第n weekday (月=0) の日付。"""
    d = datetime.date(year, month, 1)
    d += datetime.timedelta(days=(weekday - d.weekday()) % 7 + (n - 1) * 7)
    return d


def builtin_holidays(year):
    """祝日法の現行ルールによる内蔵計算 (2022年以降)。

    自動取得もキャッシュも無い年 (オフライン初回やCSVの範囲外) の
    フォールバック。振替休日と国民の休日も含む。
    """
    if year < 2022:
        return {}
    # 春分・秋分の近似式 (1980-2099年で有効)
    spring = int(20.8431 + 0.242194 * (year - 1980)) - (year - 1980) // 4
    autumn = int(23.2488 + 0.242194 * (year - 1980)) - (year - 1980) // 4
    base = {
        datetime.date(year, 1, 1): "元日",
        _nth_weekday(year, 1, 0, 2): "成人の日",
        datetime.date(year, 2, 11): "建国記念の日",
        datetime.date(year, 2, 23): "天皇誕生日",
        datetime.date(year, 3, spring): "春分の日",
        datetime.date(year, 4, 29): "昭和の日",
        datetime.date(year, 5, 3): "憲法記念日",
        datetime.date(year, 5, 4): "みどりの日",
        datetime.date(year, 5, 5): "こどもの日",
        _nth_weekday(year, 7, 0, 3): "海の日",
        datetime.date(year, 8, 11): "山の日",
        _nth_weekday(year, 9, 0, 3): "敬老の日",
        datetime.date(year, 9, autumn): "秋分の日",
        _nth_weekday(year, 10, 0, 2): "スポーツの日",
        datetime.date(year, 11, 3): "文化の日",
        datetime.date(year, 11, 23): "勤労感謝の日",
    }
    holidays = dict(base)
    # 国民の休日: 前後を祝日に挟まれた日 (日曜を除く)
    for d in list(base):
        mid = d + datetime.timedelta(days=1)
        if mid not in holidays and mid.weekday() != 6 and \
                mid + datetime.timedelta(days=1) in base:
            holidays[mid] = "休日"
    # 振替休日: 祝日が日曜なら、後の祝日でない最初の日
    for d in sorted(base):
        if d.weekday() == 6:
            sub = d + datetime.timedelta(days=1)
            while sub in holidays:
                sub += datetime.timedelta(days=1)
            holidays[sub] = "休日"
    return {d.isoformat(): name for d, name in sorted(holidays.items())
            if d.year == year}


def list_desktop_apps():
    """インストール済みアプリ (.desktop) の [(名前, コマンド)] 一覧。"""
    dirs = [os.path.expanduser("~/.local/share/applications"),
            "/usr/share/applications",
            "/usr/local/share/applications"]
    seen, apps = set(), []
    for d in dirs:
        try:
            names = sorted(os.listdir(d))
        except OSError:
            continue
        for fn in names:
            if not fn.endswith(".desktop") or fn in seen:
                continue
            seen.add(fn)
            vals = {}
            try:
                with open(os.path.join(d, fn), encoding="utf-8",
                          errors="replace") as f:
                    in_entry = False
                    for line in f:
                        line = line.strip()
                        if line.startswith("["):
                            in_entry = line == "[Desktop Entry]"
                        elif in_entry and "=" in line:
                            k, v = line.split("=", 1)
                            vals.setdefault(k.strip(), v.strip())
            except OSError:
                continue
            if vals.get("Type", "Application") != "Application":
                continue
            if vals.get("NoDisplay") == "true" or \
                    vals.get("Hidden") == "true":
                continue
            name = vals.get("Name[ja]") or vals.get("Name")
            exe = vals.get("Exec", "")
            exe = re.sub(r"\s*%[fFuUdDnNickvm]", "", exe).strip()
            if name and exe:
                apps.append((name, exe))
    apps.sort(key=lambda a: a[0].lower())
    return apps


def pick_app(parent, label_var, cmd_var):
    """アプリ一覧から選んで名前/コマンド欄に入れる小窓。"""
    apps = list_desktop_apps()
    win = tk.Toplevel(parent)
    win.title("アプリから選ぶ")
    win.configure(bg=TEAL_D)
    win.geometry("520x480")
    win.transient(parent)
    query = tk.StringVar()
    tk.Entry(win, textvariable=query, font=FONT, bg="white", fg="black",
             relief="sunken", bd=2).pack(fill="x", padx=6, pady=6)
    lst = tk.Listbox(win, font=FONT, bg=GREY_L, fg="black",
                     selectbackground=TEAL, selectforeground="white",
                     relief="sunken", bd=2, activestyle="none",
                     exportselection=False)
    lst.pack(fill="both", expand=True, padx=6, pady=(0, 6))
    shown = []

    def redraw(*_):
        q = query.get().lower()
        shown[:] = [a for a in apps if q in a[0].lower() or q in a[1].lower()]
        lst.delete(0, "end")
        for name, exe in shown:
            lst.insert("end", f"{name}  ({exe})")
        if shown:
            lst.selection_set(0)

    def choose(_e=None):
        cur = lst.curselection()
        if cur:
            name, exe = shown[cur[0]]
            label_var.set(name)
            cmd_var.set(exe)
        win.destroy()

    query.trace_add("write", redraw)
    lst.bind("<Double-Button-1>", choose)
    lst.bind("<Return>", choose)
    win.bind("<Escape>", lambda e: (win.destroy(), "break")[1])
    bottom = tk.Frame(win, bg=TEAL_D)
    bottom.pack(fill="x", padx=6, pady=(0, 6))
    tk.Button(bottom, text="キャンセル", font=FONT_S, bg=GREY, fg="black",
              relief="raised", bd=2, activebackground=GREY_L,
              command=win.destroy).pack(side="right", padx=2)
    tk.Button(bottom, text="選ぶ", font=FONT_S, bg=ORANGE, fg="white",
              relief="raised", bd=2, activebackground=GREY_L,
              command=choose).pack(side="right", padx=2)
    redraw()
    win.lift()
    win.focus_force()


class App(tk.Tk):
    def __init__(self, maximized=True):
        super().__init__()
        self.cfg = load_config()
        self.page = 0
        self.sel = 0
        today = datetime.date.today()
        self._cal_today = today
        self._cal_view = (today.year, today.month)
        self._cal_sel = today
        self._cal_follow = True
        self.title("ランチャー")
        self._hidden = False
        self._toggle_requested = False
        # パネルプラグインのボタンから SIGUSR1 で表示/非表示を切り替える。
        # ハンドラではフラグだけ立て、実際の切替は after ポーリングで行う
        try:
            signal.signal(signal.SIGUSR1,
                          lambda *_: setattr(self, "_toggle_requested", True))
        except (ValueError, OSError):
            pass
        try:
            os.makedirs(os.path.dirname(pidfile_path()), exist_ok=True)
            with open(pidfile_path(), "w") as f:
                f.write(str(os.getpid()))
        except OSError:
            pass
        self.bind("<Destroy>", self._on_destroy)
        self.after(100, self._poll_toggle)
        self._fullscreen = False
        self.geometry("1280x768")
        self._maximized = maximized
        if maximized:
            # タイトルバーを消すため、まず DOCK タイプで出す。
            # overrideredirectだとフォーカスが来ずキー操作が効かず、
            # _MOTIF_WM_HINTSはxfwm4が無視した。DOCKなら装飾なしで
            # キーも効く。表示直後にタイプを NORMAL に戻す (装飾は戻らない)。
            # ウィンドウ一覧には出さず、パネルのMENUボタンで
            # 表示/非表示を切り替える (SIGUSR1)。
            # 配置はパネルを除く作業領域いっぱい。
            self.withdraw()
        self.configure(bg=TEAL_D)
        self._editor = None
        self._system_win = None
        self._clock_win = None
        self._holiday_win = None
        # 祝日: 自動取得分はキャッシュから読み、古ければ裏で再取得
        self._holidays_fetched, self._holidays_auto = load_holiday_cache()
        self._builtin_cache = {}
        self._fetching = False
        self._fetch_result = None
        self._holiday_status_msg = None
        self._build()
        # サブウィンドウ表示中はランチャーのキーを止める
        # (入力欄やサブウィンドウ側のキー操作と競合するため)
        def guard(fn):
            return lambda e, fn=fn: None if (self._editor or
                                             self._system_win or
                                             self._clock_win or
                                             self._holiday_win) else fn()
        self.bind_all("<Escape>", guard(self.open_system))
        self.bind_all("<F11>", guard(self.toggle_fullscreen))
        self.bind_all("<F2>", guard(lambda: self.open_editor()))
        self.bind_all("q", guard(self.destroy))
        for i in range(10):
            self.bind_all(str((i + 1) % 10),
                          guard(lambda i=i: self.set_page(i)))
        self.bind_all("<Up>", guard(lambda: self.move(-2)))
        self.bind_all("<Down>", guard(lambda: self.move(2)))
        self.bind_all("<Left>", guard(lambda: self.move(-1)))
        self.bind_all("<Right>", guard(lambda: self.move(1)))
        self.bind_all("<Return>", guard(self.launch_sel))
        self.refresh()
        self.draw_calendar()
        self.update_holiday_status()
        self.apply_clock_format()
        self.tick()
        if self._holiday_cache_stale():
            self.start_holiday_fetch()
        if self._maximized:
            self.update_idletasks()
            self._set_window_type("_NET_WM_WINDOW_TYPE_DOCK")
            self._place_workarea()
            self.deiconify()
            # xfwm4がDOCKとして装飾なしで出した後にNORMALへ戻す。
            # 早すぎるとxfwm4がNORMALとして装飾してしまうので待つ
            self.after(800, self._restore_normal_type)
        self.focus_force()
        self.bind_all("<Button-1>", self._focus_main, add="+")

    def _focus_main(self, e):
        # サブウィンドウ内のクリックで本体へフォーカスを奪わない。
        # SYSTEMはメイン画面内のモーダルなので、表示中も奪わない
        # (奪うとSYSTEM側のキー操作が効かなくなる)
        if self._system_win:
            return
        try:
            if e.widget.winfo_toplevel() is self:
                self.focus_force()
        except Exception:
            pass

    # ---------- window placement ----------
    def _workarea(self):
        """パネルを除く作業領域 (x, y, w, h)。取得できなければ画面全体。"""
        try:
            out = subprocess.run(
                ["xprop", "-root", "_NET_WORKAREA"],
                capture_output=True, text=True, timeout=2).stdout
            nums = [int(n) for n in re.findall(r"\d+", out.split("=", 1)[1])]
            if len(nums) >= 4 and nums[2] > 0 and nums[3] > 0:
                return nums[:4]
        except Exception:
            pass
        return 0, 0, self.winfo_screenwidth(), self.winfo_screenheight()

    def _place_workarea(self):
        x, y, w, h = self._workarea()
        self.geometry(f"{w}x{h}+{x}+{y}")

    # ---------- X11 helpers ----------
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
        # winfo_id()は内側ウィンドウで、その親がクライアント
        # ウィンドウ。表示前に掴んで保持する
        # (表示後は親がWMフレームに変わるため)。
        if getattr(self, "_client_wid", None) is None:
            x, dpy = self._x11()
            root = ctypes.c_ulong()
            parent = ctypes.c_ulong()
            children = ctypes.POINTER(ctypes.c_ulong)()
            n = ctypes.c_uint()
            x.XQueryTree(ctypes.c_void_p(dpy),
                         ctypes.c_ulong(self.winfo_id()),
                         ctypes.byref(root), ctypes.byref(parent),
                         ctypes.byref(children), ctypes.byref(n))
            self._client_wid = parent.value or self.winfo_id()
        return self._client_wid

    def _set_window_type(self, type_name):
        try:
            x, dpy = self._x11()
            atom = ctypes.c_ulong(self._atom(type_name))
            x.XChangeProperty(
                ctypes.c_void_p(dpy), ctypes.c_ulong(self._client_id()),
                ctypes.c_ulong(self._atom("_NET_WM_WINDOW_TYPE")),
                ctypes.c_ulong(self._atom("ATOM")), 32, 0,  # PropModeReplace
                ctypes.byref(atom), 1)
            x.XFlush(ctypes.c_void_p(dpy))
        except Exception:
            pass

    def _restore_normal_type(self):
        """装飾なしのままタイプをNORMALに戻し、一覧除外を付ける。"""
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

            # ウィンドウ一覧には出さない (パネルのMENUボタンが入口)。
            # SKIP_TASKBAR / SKIP_PAGER は付け、STICKY は外す
            for name, action in (("_NET_WM_STATE_SKIP_TASKBAR", 1),
                                 ("_NET_WM_STATE_SKIP_PAGER", 1),
                                 ("_NET_WM_STATE_STICKY", 0)):
                ev = XEvent()
                ev.xclient.type = 33  # ClientMessage
                ev.xclient.window = self._client_id()
                ev.xclient.message_type = self._atom("_NET_WM_STATE")
                ev.xclient.format = 32
                ev.xclient.data[0] = action  # 1=ADD, 0=REMOVE
                ev.xclient.data[1] = self._atom(name)
                ev.xclient.data[3] = 1  # source: application
                x.XSendEvent(ctypes.c_void_p(dpy), ctypes.c_ulong(root),
                             False, ctypes.c_long(0x180000),
                             ctypes.byref(ev))
            x.XFlush(ctypes.c_void_p(dpy))
        except Exception:
            pass

    def _on_destroy(self, e):
        if e.widget is self:
            try:
                with open(pidfile_path()) as f:
                    if int(f.read().strip()) == os.getpid():
                        os.unlink(pidfile_path())
            except (OSError, ValueError):
                pass

    def _poll_toggle(self):
        if self._toggle_requested:
            self._toggle_requested = False
            self.toggle_visible()
        self.after(100, self._poll_toggle)

    def _is_frontmost(self):
        """ランチャーが通常ウィンドウの中で最前面かどうか。

        パネル(MENU)クリックではパネル側にフォーカスが移ることが
        あるため、アクティブ判定にフォーカスは使わず、Xの
        スタッキング順で見る。自分より上に、表示中の通常/ダイアログ
        ウィンドウ(パネル等のDOCKやデスクトップは除く)があれば
        背面とみなす。判定できなければ True (従来のトグル動作)。
        """
        try:
            x, dpy = self._x11()
            root = x.XDefaultRootWindow(ctypes.c_void_p(dpy))
            rroot = ctypes.c_ulong()
            parent = ctypes.c_ulong()
            children = ctypes.POINTER(ctypes.c_ulong)()
            n = ctypes.c_uint()
            if not x.XQueryTree(ctypes.c_void_p(dpy),
                                ctypes.c_ulong(root),
                                ctypes.byref(rroot),
                                ctypes.byref(parent),
                                ctypes.byref(children),
                                ctypes.byref(n)):
                return True
            stack = [children[i] for i in range(n.value)]
            x.XFree(children)
            mine = self._client_id()
            if mine not in stack:
                return True
            above = stack[stack.index(mine) + 1:]
            for wid in above:
                try:
                    out = subprocess.run(
                        ["xprop", "-id", str(wid),
                         "_NET_WM_WINDOW_TYPE", "WM_STATE"],
                        capture_output=True, text=True,
                        timeout=2).stdout
                except Exception:
                    continue
                if "DOCK" in out or "DESKTOP" in out:
                    continue  # パネル/デスクトップは数えない
                if "IconicState" in out or "WithdrawnState" in out:
                    continue  # 最小化/非表示は数えない
                if "_NET_WM_WINDOW_TYPE" in out or "WM_STATE" in out:
                    return False  # 上に通常ウィンドウがある=背面
            return True
        except Exception:
            return True

    def _bring_front(self):
        self.lift()
        self.focus_force()
        for win in (self._editor, self._clock_win, self._holiday_win):
            if win is not None:
                try:
                    win.lift()
                    win.focus_force()
                except Exception:
                    pass

    def toggle_visible(self):
        """パネルボタン用: 非表示/背面なら前面化、最前面なら隠す。

        表示中でも他アプリの背面にある時は、隠すのではなく
        前面に出してアクティブ化する (2026-12-20 ユーザー指摘)。
        """
        if self._hidden:
            self._hidden = False
            self.deiconify()
            if self._maximized and not self._fullscreen:
                self._place_workarea()
            self._bring_front()
            # 再表示で一覧除外が外れることがあるので付け直す
            self.after(300, self._restore_normal_type)
        elif self._editor or self._clock_win or self._holiday_win:
            # 編集系サブウィンドウ表示中は隠さず前面に出すだけ
            self._bring_front()
        elif not self._is_frontmost():
            # 背面にある: 隠さず前面化してアクティブにする
            self._bring_front()
        else:
            self._hidden = True
            self.withdraw()

    def toggle_fullscreen(self):
        self._fullscreen = not self._fullscreen
        if self._fullscreen:
            # NORMALタイプだとgeometry指定だけでは作業領域に
            # 押し戻されるため、本物の全画面状態にする
            self.attributes("-fullscreen", True)
        else:
            self.attributes("-fullscreen", False)
            self._place_workarea()
        self.lift()
        self.focus_force()
        self.bind_all("<Button-1>", self._focus_main, add="+")

    # ---------- layout ----------
    def _build(self):
        top = tk.Frame(self, bg=TEAL_D)
        top.pack(fill="x", padx=6, pady=(6, 2))
        self.tabs = []
        for i in range(10):
            b = tk.Button(top, text=str(i + 1), width=3, font=FONT_S,
                          bg=GREY, fg="black", relief="raised", bd=2,
                          activebackground=GREY_L,
                          command=lambda i=i: self.set_page(i))
            b.pack(side="left", padx=1)
            self.tabs.append(b)
        self.title_lbl = tk.Label(top, text=self.cfg["title"], font=FONT_B,
                                  bg=GREY_L, fg="black", relief="sunken", bd=2)
        self.title_lbl.pack(side="left", expand=True, fill="x", padx=8)
        tk.Button(top, text="時間設定", font=FONT_S, bg=GREY,
                  fg="black", relief="raised", bd=2, padx=8,
                  activebackground=GREY_L,
                  command=self.open_clock_settings).pack(side="right")
        tk.Label(top, text="都市選択", font=FONT_S, bg=GREY,
                 fg="black", relief="raised", bd=2, padx=8
                 ).pack(side="right", padx=(0, 4))

        mid = tk.Frame(self, bg=TEAL)
        mid.pack(fill="both", expand=True, padx=6, pady=2)
        left = tk.Frame(mid, bg=TEAL, relief="sunken", bd=2)
        left.pack(side="left", fill="both", expand=True)
        self.buttons = []
        for r in range(10):
            left.rowconfigure(r, weight=1)
            for c in range(2):
                left.columnconfigure(c, weight=1)
                b = tk.Button(left, text="", font=FONT, anchor="w", padx=12,
                              bg=GREY, fg="black", relief="raised", bd=2,
                              activebackground=GREY_L,
                              command=lambda i=r * 2 + c: self.launch(i))
                b.grid(row=r, column=c, sticky="nsew", padx=2, pady=1)
                b.bind("<Button-3>",
                       lambda e, i=r * 2 + c: self.open_editor(i))
                self.buttons.append(b)

        right = tk.Frame(mid, bg=TEAL, width=300)
        right.pack(side="right", fill="y", padx=(6, 0))
        right.pack_propagate(False)
        self.clock_lbl = tk.Label(right, font=FONT, bg=GREY, fg="black",
                                  relief="sunken", bd=2, justify="center",
                                  cursor="hand2")
        self.clock_lbl.pack(fill="x", pady=(0, 4))
        self.clock_lbl.bind("<Button-1>",
                            lambda e: self.open_clock_settings())
        self.canvas = tk.Canvas(right, width=280, height=190, bg=GREY,
                                relief="sunken", bd=2, highlightthickness=0,
                                cursor="hand2")
        self.canvas.pack(fill="x", pady=(0, 4))
        self.canvas.bind("<Button-1>",
                         lambda e: self.open_clock_settings())
        self.cal_frame = tk.Frame(right, bg=GREY, relief="sunken", bd=2)
        self.cal_frame.pack(fill="both", expand=True)
        cal_head = tk.Frame(self.cal_frame, bg=GREY)
        cal_head.pack(fill="x", padx=6, pady=(6, 0))
        tk.Button(cal_head, text="◀", font=FONT_S, width=3, bg=GREY,
                  fg="black", relief="raised", bd=2,
                  activebackground=GREY_L,
                  command=lambda: self.shift_month(-1)).pack(side="left")
        self.cal_title = tk.Label(cal_head, font=FONT, bg=GREY,
                                  fg="black")
        self.cal_title.pack(side="left", expand=True)
        tk.Button(cal_head, text="今日", font=FONT_S, bg=GREY,
                  fg="black", relief="raised", bd=2,
                  activebackground=GREY_L,
                  command=self.go_today).pack(side="right", padx=(4, 0))
        tk.Button(cal_head, text="▶", font=FONT_S, width=3, bg=GREY,
                  fg="black", relief="raised", bd=2,
                  activebackground=GREY_L,
                  command=lambda: self.shift_month(1)).pack(side="right")
        self.cal_sel_lbl = tk.Label(self.cal_frame, font=FONT_S, bg=GREY,
                                    fg="black", wraplength=284,
                                    justify="center")
        self.cal_sel_lbl.pack(fill="x", padx=4, pady=(2, 0))
        self.cal_grid = tk.Frame(self.cal_frame, bg=GREY)
        self.cal_grid.pack(fill="x", padx=8, pady=4)
        for c in range(7):
            # uniformで列幅を均一に (祝日の太字で列が広がらないように)
            self.cal_grid.columnconfigure(c, weight=1, uniform="cal")
        hol_row = tk.Frame(self.cal_frame, bg=GREY)
        hol_row.pack(fill="x", padx=6, pady=(0, 6))
        self.holiday_status = tk.Label(
            hol_row, font=("Noto Sans CJK JP", 9), bg=GREY, fg=GREY_D,
            anchor="w", justify="left", wraplength=168)
        self.holiday_status.pack(side="left", fill="x", expand=True)
        tk.Button(hol_row, text="取得", font=FONT_S, bg=GREY,
                  fg="black", relief="raised", bd=2, padx=4,
                  activebackground=GREY_L,
                  command=lambda: self.start_holiday_fetch(force=True)
                  ).pack(side="right", padx=(4, 0))
        tk.Button(hol_row, text="祝日登録", font=FONT_S, bg=GREY,
                  fg="black", relief="raised", bd=2, padx=4,
                  activebackground=GREY_L,
                  command=lambda: self.open_holiday_editor(self._cal_sel)
                  ).pack(side="right")

        self.status = tk.Label(self, font=FONT_S, bg=GREY, fg="black",
                               relief="sunken", bd=2, anchor="w", padx=10)
        self.status.pack(fill="x", padx=6, pady=2)
        foot = tk.Frame(self, bg=TEAL_D)
        foot.pack(fill="x", padx=6, pady=(0, 6))
        tk.Label(foot, text="Esc: SYSTEM   1-0: ページ   右クリック/F2: 項目編集   日付右クリック: 祝日登録   時計クリック: 時計設定   F11: 全画面   q: 終了",
                 font=FONT_S, bg=TEAL_D, fg="white").pack(side="right")

    # ---------- state ----------
    def items(self):
        pages = self.cfg["pages"]
        return pages[self.page] if self.page < len(pages) else []

    def set_page(self, i):
        self.page, self.sel = i, 0
        self.refresh()

    def open_system(self):
        """SYSTEMメニューをメイン画面下部にモーダル表示する。

        別ウィンドウにするとタイトルバーが出るため、メイン画面内に
        フレームを重ねて (place) 出し、grabでメイン側の操作を止める。
        """
        if self._system_win:
            self._system_win.lift()
            self._system_win.focus_force()
            return
        if self._editor or self._clock_win or self._holiday_win:
            return
        items = self.cfg["system"]
        # 6列x4段=24枠。項目が無い枠も空ボタンとして表示する
        cols, rows = SYSTEM_COLS, SYSTEM_ROWS
        win = tk.Frame(self, bg=TEAL_D, relief="raised", bd=2)
        self._system_win = win
        h = 12 + rows * 44
        win.place(x=12, rely=1.0, y=-14, relwidth=1.0, width=-24,
                  height=h, anchor="sw")
        grid = tk.Frame(win, bg=TEAL, relief="sunken", bd=2)
        grid.pack(fill="both", expand=True, padx=6, pady=6)
        for c in range(cols):
            grid.columnconfigure(c, weight=1, uniform="system")
        state = {"sel": 0}
        btns = []

        def close():
            if self._system_win is win:
                self._system_win = None
            try:
                win.grab_release()
            except Exception:
                pass
            win.destroy()
            self.focus_force()

        def edit_item(i):
            close()
            self.open_editor(sel=i, page="system",
                             return_to_system=True)

        def choose(i):
            if 0 <= i < SYSTEM_SLOTS:
                item = items[i] if i < len(items) else {}
                # 空ボタン (項目なし) はクリックでその枠の編集を開く
                if not item.get("command") \
                        or item.get("command") == "__edit__":
                    edit_item(i)
                    return
                close()
                self.launch_item(item, return_to_system=True)

        def redraw():
            for i, b in enumerate(btns):
                on = i == state["sel"]
                b.configure(bg=GREY_L if on else GREY,
                            relief="sunken" if on else "raised")

        def move(d):
            state["sel"] = max(0, min(SYSTEM_SLOTS - 1,
                                      state["sel"] + d))
            redraw()

        def bind_keys(w):
            # フレームと各ボタンに付ける (ボタンにフォーカスが
            # 移ってもキー操作が効くように)
            w.bind("<Escape>", lambda e: (close(), "break")[1])
            w.bind("<Up>", lambda e: (move(-cols), "break")[1])
            w.bind("<Down>", lambda e: (move(cols), "break")[1])
            w.bind("<Left>", lambda e: (move(-1), "break")[1])
            w.bind("<Right>", lambda e: (move(1), "break")[1])
            w.bind("<Return>",
                   lambda e: (choose(state["sel"]), "break")[1])
            w.bind("<F2>",
                   lambda e: (edit_item(state["sel"]), "break")[1])

        for i in range(SYSTEM_SLOTS):
            item = items[i] if i < len(items) else {}
            b = tk.Button(grid, text=item.get("label", ""), font=FONT,
                          anchor="center", padx=4, bg=GREY, fg="black",
                          relief="raised", bd=2, activebackground=GREY_L,
                          command=lambda i=i: choose(i))
            b.grid(row=i // cols, column=i % cols, sticky="nsew",
                   padx=2, pady=2)
            b.bind("<Enter>", lambda e, i=i: (state.update(sel=i),
                                              redraw()))
            b.bind("<FocusIn>", lambda e, i=i: (state.update(sel=i),
                                                redraw()))
            b.bind("<Button-3>", lambda e, i=i: (edit_item(i),
                                                 "break")[1])
            bind_keys(b)
            btns.append(b)
        for r in range(rows):
            grid.rowconfigure(r, weight=1)
        bind_keys(win)
        redraw()
        win.lift()
        win.update_idletasks()
        win.focus_force()
        try:
            # メイン画面側のクリック/キーを止める (モーダル)
            win.grab_set()
        except Exception:
            pass

    def move(self, d):
        self.sel = max(0, min(19, self.sel + d))
        self.refresh()

    def refresh(self):
        items = self.items()
        self.title_lbl.configure(text=self.cfg["title"])
        for i, b in enumerate(self.buttons):
            label = items[i]["label"] if i < len(items) else ""
            b.configure(text=label,
                        bg=GREY_L if i == self.sel else GREY,
                        relief="sunken" if i == self.sel else "raised")
        for i, t in enumerate(self.tabs):
            on = i == self.page
            t.configure(bg=GREY_L if on else GREY,
                        relief="sunken" if on else "raised")
        try:
            with open("/proc/meminfo") as f:
                mem = {ln.split(":")[0]: int(ln.split()[1])
                       for ln in f if ":" in ln}
            free_mb = mem.get("MemAvailable", 0) // 1024
            total_mb = mem.get("MemTotal", 0) // 1024
        except Exception:
            free_mb = total_mb = 0
        self.status.configure(
            text=(f"● MAIN  空き {free_mb} MB / {total_mb} MB    "
                  f"● OS  Linux {platform.release()}    "
                  f"● 標準使用FEP  Mozc    "
                  f"● ページ {self.page + 1} / 10"))

    def launch_sel(self):
        self.launch(self.sel)

    def launch(self, i):
        items = self.items()
        if i >= len(items):
            return
        self.sel = i
        self.refresh()
        self.launch_item(items[i])

    def launch_item(self, item, return_to_system=False):
        cmd = item.get("command", "")
        if cmd == "__quit__":
            self.destroy()
            return
        if cmd == "__edit__":
            self.open_editor(return_to_system=return_to_system)
            return
        if cmd == "__clock__":
            self.open_clock_settings(
                return_to_system=return_to_system)
            return
        if cmd:
            subprocess.Popen(cmd, shell=True,
                             stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL,
                             start_new_session=True)

    # ---------- 項目編集GUI ----------
    def open_editor(self, sel=None, page=None, return_to_system=False):
        if self._editor:
            self._editor.lift()
            return
        if self._holiday_win:
            self._holiday_win.lift()
            return
        # 編集中の作業コピー (キャンセルで捨てる)
        work = json.loads(json.dumps(self.cfg))
        win = tk.Toplevel(self)
        self._editor = win
        win.title("項目編集")
        win.configure(bg=TEAL_D)
        win.geometry("860x560")
        win.transient(self)
        state = {"page": page if page is not None else self.page,
                 "sel": sel if sel is not None else
                 (0 if page is not None else self.sel)}

        def cur_items():
            if state["page"] == "system":
                return work["system"]
            return work["pages"][state["page"]]

        # ページタブ
        top = tk.Frame(win, bg=TEAL_D)
        top.pack(fill="x", padx=6, pady=(6, 2))
        tk.Label(top, text="ページ", font=FONT_S, bg=TEAL_D,
                 fg="white").pack(side="left", padx=(0, 4))
        tab_btns = []
        for i in range(10):
            b = tk.Button(top, text=str(i + 1), width=3, font=FONT_S,
                          bg=GREY, fg="black", relief="raised", bd=2,
                          activebackground=GREY_L,
                          command=lambda i=i: set_page(i))
            b.pack(side="left", padx=1)
            tab_btns.append(b)
        sys_btn = tk.Button(top, text="SYSTEM", font=FONT_S, bg=GREY,
                            fg="black", relief="raised", bd=2,
                            activebackground=GREY_L,
                            command=lambda: set_page("system"))
        sys_btn.pack(side="left", padx=(6, 1))
        tab_btns.append(sys_btn)

        mid = tk.Frame(win, bg=TEAL, relief="sunken", bd=2)
        mid.pack(fill="both", expand=True, padx=6, pady=2)
        lst = tk.Listbox(mid, font=FONT, bg=GREY_L, fg="black",
                         selectbackground=TEAL, selectforeground="white",
                         relief="sunken", bd=2, activestyle="none",
                         exportselection=False)
        lst.pack(side="left", fill="both", expand=True, padx=4, pady=4)
        side = tk.Frame(mid, bg=TEAL)
        side.pack(side="right", fill="y", padx=4, pady=4)

        def mkbtn(text, cmd):
            tk.Button(side, text=text, font=FONT_S, width=14, bg=GREY,
                      fg="black", relief="raised", bd=2,
                      activebackground=GREY_L, command=cmd
                      ).pack(fill="x", pady=2)

        form = tk.Frame(win, bg=TEAL, relief="sunken", bd=2)
        form.pack(fill="x", padx=6, pady=2)
        tk.Label(form, text="名前", font=FONT_S, bg=TEAL,
                 fg="white").grid(row=0, column=0, padx=6, pady=4, sticky="e")
        label_var = tk.StringVar()
        tk.Entry(form, textvariable=label_var, font=FONT, bg="white",
                 fg="black", relief="sunken", bd=2).grid(
                     row=0, column=1, sticky="ew", padx=4, pady=4)
        tk.Label(form, text="コマンド", font=FONT_S, bg=TEAL,
                 fg="white").grid(row=1, column=0, padx=6, pady=4, sticky="e")
        cmd_var = tk.StringVar()
        tk.Entry(form, textvariable=cmd_var, font=FONT, bg="white",
                 fg="black", relief="sunken", bd=2).grid(
                     row=1, column=1, sticky="ew", padx=4, pady=4)
        form.columnconfigure(1, weight=1)
        tk.Button(form, text="アプリから選ぶ…", font=FONT_S, bg=GREY,
                  fg="black", relief="raised", bd=2,
                  activebackground=GREY_L,
                  command=lambda: pick_app(win, label_var, cmd_var)
                  ).grid(row=0, column=2, rowspan=2, padx=6, pady=4)

        def fill_form():
            items = cur_items()
            if 0 <= state["sel"] < len(items):
                label_var.set(items[state["sel"]].get("label", ""))
                cmd_var.set(items[state["sel"]].get("command", ""))
            else:
                label_var.set("")
                cmd_var.set("")

        def apply_form():
            items = cur_items()
            if 0 <= state["sel"] < len(items):
                items[state["sel"]]["label"] = label_var.get()
                items[state["sel"]]["command"] = cmd_var.get()

        def redraw():
            items = cur_items()
            lst.delete(0, "end")
            for i, it in enumerate(items):
                lst.insert("end", f"{i + 1:2d}. "
                           f"{it.get('label', '') or '(空き)'}")
            if items:
                state["sel"] = max(0, min(state["sel"], len(items) - 1))
                lst.selection_set(state["sel"])
                lst.see(state["sel"])
            for i, b in enumerate(tab_btns):
                on = (state["page"] == i or
                      (i == 10 and state["page"] == "system"))
                b.configure(bg=GREY_L if on else GREY,
                            relief="sunken" if on else "raised")
            fill_form()

        def set_page(p):
            apply_form()
            state["page"], state["sel"] = p, 0
            redraw()

        def on_select(_e=None):
            cur = lst.curselection()
            if cur and cur[0] != state["sel"]:
                apply_form()
                state["sel"] = cur[0]
                redraw()

        lst.bind("<<ListboxSelect>>", on_select)

        def add_item():
            apply_form()
            items = cur_items()
            cap = SYSTEM_SLOTS if state["page"] == "system" else 20
            if len(items) >= cap:
                # 枠が埋まっていても空き枠があればそこを新規項目にする
                for i, it in enumerate(items):
                    if not it.get("label") and not it.get("command"):
                        items[i] = {"label": "新しい項目", "command": ""}
                        state["sel"] = i
                        redraw()
                        return
                return
            items.insert(state["sel"] + 1 if items else 0,
                         {"label": "新しい項目", "command": ""})
            state["sel"] = state["sel"] + 1 if items[:-1] else 0
            redraw()

        def del_item():
            items = cur_items()
            if 0 <= state["sel"] < len(items):
                del items[state["sel"]]
                redraw()

        def move_item(d):
            apply_form()
            items = cur_items()
            i, j = state["sel"], state["sel"] + d
            if 0 <= i < len(items) and 0 <= j < len(items):
                items[i], items[j] = items[j], items[i]
                state["sel"] = j
                redraw()

        mkbtn("追加", add_item)
        mkbtn("削除", del_item)
        mkbtn("上へ", lambda: move_item(-1))
        mkbtn("下へ", lambda: move_item(1))

        def close():
            self._editor = None
            win.destroy()
            self.focus_force()
            # SYSTEMから開いた編集は、保存/キャンセルどちらでも
            # SYSTEMモーダルに戻る (編集後にメニューが消えないように)
            if return_to_system:
                self.open_system()

        def save():
            apply_form()
            save_config_file(work)
            self.cfg = load_config()
            self.refresh()
            self.apply_clock_format()
            close()

        bottom = tk.Frame(win, bg=TEAL_D)
        bottom.pack(fill="x", padx=6, pady=(2, 6))
        tk.Label(bottom,
                 text="名前/コマンドを直して「保存」で即反映 (config.json.bakに前回分)",
                 font=FONT_S, bg=TEAL_D, fg="white").pack(side="left")
        tk.Button(bottom, text="キャンセル", font=FONT, bg=GREY,
                  fg="black", relief="raised", bd=2,
                  activebackground=GREY_L, command=close
                  ).pack(side="right", padx=2)
        tk.Button(bottom, text="保存", font=FONT, bg=ORANGE, fg="white",
                  relief="raised", bd=2, activebackground=GREY_L,
                  command=save).pack(side="right", padx=2)
        win.protocol("WM_DELETE_WINDOW", close)
        win.bind("<Escape>", lambda e: (close(), "break")[1])
        redraw()
        win.lift()
        win.focus_force()

    # ---------- clock settings ----------
    def apply_clock_format(self):
        style = self.cfg["clock"]["style"]
        if style == "digital":
            self.canvas.pack_forget()
            self.clock_lbl.configure(
                font=("Noto Sans CJK JP", 22, "bold"))
        else:
            self.clock_lbl.configure(font=FONT)
            if not self.canvas.winfo_ismapped():
                self.canvas.pack(fill="x", pady=(0, 4),
                                 before=self.cal_frame)
        self._draw_clock()

    def open_clock_settings(self, return_to_system=False):
        if self._clock_win:
            self._clock_win.lift()
            return
        if self._editor or self._system_win or self._holiday_win:
            return
        win = tk.Toplevel(self)
        self._clock_win = win
        win.title("時計設定")
        win.configure(bg=TEAL_D)
        win.transient(self)
        w, h = 420, 360
        self.update_idletasks()
        x = self.winfo_rootx() + (self.winfo_width() - w) // 2
        y = self.winfo_rooty() + (self.winfo_height() - h) // 2
        win.geometry(f"{w}x{h}+{max(0, x)}+{max(0, y)}")
        tk.Label(win, text="時計の表示形式", font=FONT_B, bg=GREY_L,
                 fg="black", relief="sunken", bd=2).pack(
                     fill="x", padx=6, pady=(6, 4))
        body = tk.Frame(win, bg=TEAL, relief="sunken", bd=2)
        body.pack(fill="both", expand=True, padx=6, pady=(0, 4))
        clock = self.cfg["clock"]
        style_var = tk.StringVar(value=clock["style"])
        hour24_var = tk.BooleanVar(value=bool(clock["hour24"]))
        seconds_var = tk.BooleanVar(value=bool(clock["seconds"]))
        date_var = tk.BooleanVar(value=bool(clock["date"]))

        def apply(*_):
            self.cfg["clock"] = {
                "style": style_var.get(),
                "hour24": hour24_var.get(),
                "seconds": seconds_var.get(),
                "date": date_var.get(),
            }
            self.apply_clock_format()
            save_config_file(self.cfg)

        for value, label in (("analog+digital", "アナログ + デジタル"),
                             ("analog", "アナログのみ"),
                             ("digital", "デジタル大表示")):
            tk.Radiobutton(body, text=label, value=value,
                           variable=style_var, font=FONT, bg=TEAL,
                           fg="white", selectcolor=TEAL_D,
                           activebackground=TEAL, activeforeground="white",
                           anchor="w", command=apply).pack(
                               fill="x", padx=12, pady=3)
        for var, label in ((hour24_var, "24時間表示 (切ると午前/午後)"),
                           (seconds_var, "秒を表示"),
                           (date_var, "日付を表示")):
            tk.Checkbutton(body, text=label, variable=var, font=FONT,
                           bg=TEAL, fg="white", selectcolor=TEAL_D,
                           activebackground=TEAL, activeforeground="white",
                           anchor="w", command=apply).pack(
                               fill="x", padx=12, pady=3)

        def close():
            if self._clock_win is win:
                self._clock_win = None
            win.destroy()
            self.focus_force()
            if return_to_system:
                self.open_system()

        bottom = tk.Frame(win, bg=TEAL_D)
        bottom.pack(fill="x", padx=6, pady=(0, 6))
        tk.Label(bottom, text="選ぶとその場で反映して保存される",
                 font=FONT_S, bg=TEAL_D, fg="white").pack(side="left")
        tk.Button(bottom, text="閉じる", font=FONT, bg=ORANGE,
                  fg="white", relief="raised", bd=2,
                  activebackground=GREY_L, command=close).pack(side="right")
        win.protocol("WM_DELETE_WINDOW", close)
        win.bind("<Escape>", lambda e: (close(), "break")[1])
        win.lift()
        win.focus_force()

    # ---------- calendar ----------
    def shift_month(self, d):
        y, m = self._cal_view
        m += d
        y += (m - 1) // 12
        m = (m - 1) % 12 + 1
        self._cal_view = (y, m)
        self._cal_follow = False
        self.draw_calendar()

    def go_today(self):
        today = datetime.date.today()
        self._cal_today = today
        self._cal_view = (today.year, today.month)
        self._cal_sel = today
        self._cal_follow = True
        self.draw_calendar()

    def select_day(self, day):
        self._cal_sel = day
        self._cal_view = (day.year, day.month)
        self._cal_follow = day == datetime.date.today()
        self.draw_calendar()

    # ---------- holidays ----------
    def holiday_name(self, day):
        """その日の祝日名。手動登録 > 自動取得 > 内蔵計算。無ければNone。"""
        iso = day.isoformat()
        manual = self.cfg.get("holidays", {})
        if iso in manual:
            return manual[iso]
        if iso in self._holidays_auto:
            return self._holidays_auto[iso]
        # 自動取得にその年の分が無ければ内蔵計算で補う
        if not any(k.startswith(f"{day.year}-")
                   for k in self._holidays_auto):
            if day.year not in self._builtin_cache:
                self._builtin_cache[day.year] = builtin_holidays(day.year)
            return self._builtin_cache[day.year].get(iso)
        return None

    def holiday_source(self, day):
        iso = day.isoformat()
        if iso in self.cfg.get("holidays", {}):
            return "手動登録"
        if iso in self._holidays_auto:
            return "自動取得"
        if self.holiday_name(day):
            return "内蔵計算"
        return None

    def _holiday_cache_stale(self):
        if not self._holidays_auto or not self._holidays_fetched:
            return True
        try:
            fetched = datetime.datetime.fromisoformat(
                self._holidays_fetched)
        except ValueError:
            return True
        return datetime.datetime.now() - fetched > \
            datetime.timedelta(days=HOLIDAY_FETCH_DAYS)

    def update_holiday_status(self, msg=None):
        if msg is not None:
            self._holiday_status_msg = msg
        if self._holiday_status_msg:
            text = self._holiday_status_msg
        elif self._holidays_auto:
            when = self._holidays_fetched[:10].replace("-", "/")
            text = f"祝日: 内閣府から取得済み ({when})"
        else:
            text = "祝日: 未取得 (内蔵計算で表示)"
        self.holiday_status.configure(text=text)

    def start_holiday_fetch(self, force=False):
        if self._fetching:
            return
        self._fetching = True
        self._fetch_result = None
        self.update_holiday_status("祝日: 取得中…")

        def work():
            try:
                holidays = fetch_holidays()
                fetched = save_holiday_cache(holidays)
                self._fetch_result = (True, fetched, holidays)
            except Exception as e:  # オフライン等。キャッシュ/内蔵で継続
                self._fetch_result = (False, str(e), None)

        threading.Thread(target=work, daemon=True).start()
        self.after(300, self._poll_holiday_fetch)

    def _poll_holiday_fetch(self):
        if self._fetch_result is None:
            self.after(300, self._poll_holiday_fetch)
            return
        ok, info, holidays = self._fetch_result
        self._fetching = False
        self._fetch_result = None
        if ok:
            self._holidays_fetched = info
            self._holidays_auto = holidays
            self._holiday_status_msg = None
            self.update_holiday_status()
            self.draw_calendar()
        elif self._holidays_auto:
            self.update_holiday_status("祝日: 取得失敗 (キャッシュで表示)")
        else:
            self.update_holiday_status("祝日: 取得失敗 (内蔵計算で表示)")

    def open_holiday_editor(self, day=None):
        """祝日の手動登録/削除ウィンドウ。dayは初期選択日。"""
        if self._holiday_win:
            self._holiday_win.lift()
            return
        if self._editor or self._system_win or self._clock_win:
            return
        if day is None:
            day = self._cal_sel
        self.select_day(day)
        win = tk.Toplevel(self)
        self._holiday_win = win
        win.title("祝日登録")
        win.configure(bg=TEAL_D)
        win.transient(self)
        w, h = 520, 560
        self.update_idletasks()
        x = self.winfo_rootx() + (self.winfo_width() - w) // 2
        y = self.winfo_rooty() + (self.winfo_height() - h) // 2
        win.geometry(f"{w}x{h}+{max(0, x)}+{max(0, y)}")
        tk.Label(win, text="祝日の手動登録", font=FONT_B, bg=GREY_L,
                 fg="black", relief="sunken", bd=2).pack(
                     fill="x", padx=6, pady=(6, 4))
        form = tk.Frame(win, bg=TEAL, relief="sunken", bd=2)
        form.pack(fill="x", padx=6, pady=(0, 4))
        date_var = tk.StringVar(value=day.strftime("%Y/%m/%d"))
        name_var = tk.StringVar()
        info_lbl = tk.Label(form, font=FONT_S, bg=TEAL, fg="white",
                            anchor="w")
        tk.Label(form, text="日付", font=FONT_S, bg=TEAL,
                 fg="white").grid(row=0, column=0, padx=6, pady=4,
                                  sticky="e")
        tk.Entry(form, textvariable=date_var, font=FONT, bg="white",
                 fg="black", relief="sunken", bd=2, width=14).grid(
                     row=0, column=1, sticky="w", padx=4, pady=4)
        tk.Label(form, text="(2026/12/25 形式)", font=FONT_S, bg=TEAL,
                 fg="white").grid(row=0, column=2, sticky="w")
        tk.Label(form, text="名前", font=FONT_S, bg=TEAL,
                 fg="white").grid(row=1, column=0, padx=6, pady=4,
                                  sticky="e")
        tk.Entry(form, textvariable=name_var, font=FONT, bg="white",
                 fg="black", relief="sunken", bd=2).grid(
                     row=1, column=1, columnspan=2, sticky="ew",
                     padx=4, pady=4)
        info_lbl.grid(row=2, column=0, columnspan=3, sticky="ew",
                      padx=6, pady=(0, 4))
        form.columnconfigure(1, weight=1)
        btn_row = tk.Frame(form, bg=TEAL)
        btn_row.grid(row=3, column=0, columnspan=3, sticky="ew",
                     padx=6, pady=(0, 6))

        mid = tk.Frame(win, bg=TEAL, relief="sunken", bd=2)
        mid.pack(fill="both", expand=True, padx=6, pady=(0, 4))
        tk.Label(mid, text="手動登録の一覧 (クリックで選択)",
                 font=FONT_S, bg=TEAL, fg="white", anchor="w").pack(
                     fill="x", padx=6, pady=(4, 0))
        lst = tk.Listbox(mid, font=FONT, bg=GREY_L, fg="black",
                         selectbackground=TEAL, selectforeground="white",
                         relief="sunken", bd=2, activestyle="none",
                         exportselection=False)
        lst.pack(fill="both", expand=True, padx=4, pady=4)
        shown = []

        def parse_date():
            s = date_var.get().strip().replace("-", "/")
            try:
                y_, m_, d_ = (int(p) for p in s.split("/"))
                return datetime.date(y_, m_, d_)
            except Exception:
                return None

        def refresh_info(*_):
            d = parse_date()
            if d is None:
                info_lbl.configure(text="日付の形式が違う")
                return
            manual = self.cfg.get("holidays", {}).get(d.isoformat())
            auto = self._holidays_auto.get(d.isoformat())
            if manual:
                info_lbl.configure(
                    text=f"{d.year}/{d.month}/{d.day}: 手動登録「{manual}」"
                         + (f" (自動取得は「{auto}」)" if auto else ""))
            elif auto:
                info_lbl.configure(
                    text=f"{d.year}/{d.month}/{d.day}: 自動取得「{auto}」"
                         " (名前を入れて登録すると手動が優先される)")
            elif self.holiday_name(d):
                info_lbl.configure(
                    text=f"{d.year}/{d.month}/{d.day}: "
                         f"内蔵計算「{self.holiday_name(d)}」")
            else:
                info_lbl.configure(
                    text=f"{d.year}/{d.month}/{d.day}: 祝日ではない")

        def load_day(d):
            date_var.set(d.strftime("%Y/%m/%d"))
            name_var.set(self.cfg.get("holidays", {}).get(
                d.isoformat(), ""))
            refresh_info()

        def redraw_list():
            shown[:] = sorted(self.cfg.get("holidays", {}).items())
            lst.delete(0, "end")
            for iso, name in shown:
                d = datetime.date.fromisoformat(iso)
                lst.insert("end",
                           f"{d.year}/{d.month:02d}/{d.day:02d}  {name}")
            if not shown:
                lst.insert("end", "(手動登録はまだ無い)")

        def on_select(_e=None):
            cur = lst.curselection()
            if cur and cur[0] < len(shown):
                load_day(datetime.date.fromisoformat(shown[cur[0]][0]))

        lst.bind("<<ListboxSelect>>", on_select)
        date_var.trace_add("write", refresh_info)

        def register():
            d = parse_date()
            name = name_var.get().strip()
            if d is None:
                info_lbl.configure(text="日付の形式が違う (例: 2026/12/25)")
                return
            if not name:
                info_lbl.configure(text="名前を入れてから登録して")
                return
            self.cfg.setdefault("holidays", {})[d.isoformat()] = name
            save_config_file(self.cfg)
            self.select_day(d)
            redraw_list()
            refresh_info()

        def delete():
            d = parse_date()
            if d is None:
                return
            if self.cfg.get("holidays", {}).pop(d.isoformat(), None) \
                    is not None:
                save_config_file(self.cfg)
                name_var.set("")
                self.draw_calendar()
                redraw_list()
            refresh_info()

        tk.Button(btn_row, text="登録", font=FONT, bg=ORANGE,
                  fg="white", relief="raised", bd=2,
                  activebackground=GREY_L, command=register).pack(
                      side="left", padx=2)
        tk.Button(btn_row, text="手動登録を削除", font=FONT_S, bg=GREY,
                  fg="black", relief="raised", bd=2,
                  activebackground=GREY_L, command=delete).pack(
                      side="left", padx=2)
        tk.Button(btn_row, text="自動取得し直す", font=FONT_S, bg=GREY,
                  fg="black", relief="raised", bd=2,
                  activebackground=GREY_L,
                  command=lambda: self.start_holiday_fetch(force=True)
                  ).pack(side="right", padx=2)

        def close():
            if self._holiday_win is win:
                self._holiday_win = None
            win.destroy()
            self.focus_force()

        bottom = tk.Frame(win, bg=TEAL_D)
        bottom.pack(fill="x", padx=6, pady=(0, 6))
        tk.Label(bottom,
                 text="手動登録は自動取得で上書きされない (config.jsonに保存)",
                 font=FONT_S, bg=TEAL_D, fg="white").pack(side="left")
        tk.Button(bottom, text="閉じる", font=FONT, bg=ORANGE,
                  fg="white", relief="raised", bd=2,
                  activebackground=GREY_L, command=close).pack(side="right")
        win.protocol("WM_DELETE_WINDOW", close)
        win.bind("<Escape>", lambda e: (close(), "break")[1])
        load_day(day)
        redraw_list()
        win.lift()
        win.focus_force()

    def draw_calendar(self):
        y, m = self._cal_view
        today = datetime.date.today()
        self._cal_today = today
        self.cal_title.configure(text=f"{y}年  {m}月")
        sel = self._cal_sel
        wd = "月火水木金土日"[sel.weekday()]
        hol = self.holiday_name(sel)
        mark = "  (今日)" if sel == today else ""
        self.cal_sel_lbl.configure(
            text=f"選択: {sel.year}/{sel.month}/{sel.day} ({wd})"
                 + (f"  {hol}" if hol else "") + mark,
            fg=HOLIDAY_RED if hol else "black")
        for w in self.cal_grid.winfo_children():
            w.destroy()
        for c, wdname in enumerate("日月火水木金土"):
            tk.Label(self.cal_grid, text=wdname, font=FONT_S, width=3,
                     bg=GREY,
                     fg=HOLIDAY_RED if c == 0 else
                     "#2848a0" if c == 6 else "black").grid(row=0, column=c)
        first = datetime.date(y, m, 1)
        start = first - datetime.timedelta(
            days=(first.weekday() + 1) % 7)  # 日曜始まり
        for i in range(42):
            day = start + datetime.timedelta(days=i)
            r, c = divmod(i, 7)
            in_month = day.month == m
            is_today = day == today
            is_sel = day == sel
            is_holiday = self.holiday_name(day) is not None
            if is_today:
                bg, fg = ORANGE, "white"
            elif is_holiday or c == 0:
                # 祝日・日曜は赤茶色の背景に白太字 (元画面の見た目)
                bg = HOLIDAY_BG if in_month else HOLIDAY_BG_DIM
                fg = "white" if in_month else GREY_L
            elif c == 6:
                # 土曜は青灰色の背景に白文字
                bg = SATURDAY_BG if in_month else SATURDAY_BG_DIM
                fg = "white" if in_month else GREY_L
            elif not in_month:
                bg, fg = GREY, GREY_D
            else:
                bg, fg = GREY, "black"
            # ホバー/フォーカス/選択でも背景色・文字色が変わらない
            # ようにする (選択は凹み+太い枠で示す。今日=オレンジは維持)
            b = tk.Button(self.cal_grid, text=str(day.day),
                          font=FONT_HOLIDAY if (is_holiday or c == 0) else FONT_S,
                          width=3, padx=0, pady=1, bg=bg, fg=fg,
                          bd=2 if is_sel else 1,
                          relief="sunken" if is_sel else "raised",
                          activebackground=bg, activeforeground=fg,
                          highlightthickness=0,
                          command=lambda day=day: self.select_day(day))
            b.grid(row=r + 1, column=c, padx=1, pady=1, sticky="ew")
            # 日付の右クリックでその日の祝日登録/削除
            b.bind("<Button-3>",
                   lambda e, day=day: (self.open_holiday_editor(day),
                                       "break")[1])

    # ---------- clock / calendar tick ----------
    def _draw_clock(self):
        now = datetime.datetime.now()
        clock = self.cfg["clock"]
        wd = "月火水木金土日"[now.weekday()]
        sec = ":%S" if clock["seconds"] else ""
        if clock["hour24"]:
            timestr = now.strftime(f"%H:%M{sec}")
        else:
            ampm = "午前" if now.hour < 12 else "午後"
            timestr = f"{ampm} {now.strftime(f'%I:%M{sec}')}"
        head = "日本時間"
        if clock["date"]:
            date = f"{now.year}/{now.month}/{now.day} ({wd})"
            # デジタル表示は大きいフォントなので、1行にすると
            # 右カラム (300px) からはみ出す。日付を別行にする
            if clock["style"] == "digital":
                lines = [head, date]
            else:
                lines = [f"{head}  {date}"]
        else:
            lines = [head]
        if clock["style"] != "analog":
            lines.append(timestr)
        self.clock_lbl.configure(text=chr(10).join(lines))
        if clock["style"] == "digital":
            return
        c = self.canvas
        c.delete("all")
        cx, cy, r = 140, 95, 82
        c.create_oval(cx - r, cy - r, cx + r, cy + r, fill=GREY_L,
                      outline=GREY_D, width=3)
        for h in range(12):
            a = math.radians(h * 30 - 90)
            c.create_line(cx + (r - 10) * math.cos(a),
                          cy + (r - 10) * math.sin(a),
                          cx + (r - 3) * math.cos(a),
                          cy + (r - 3) * math.sin(a),
                          fill="black", width=2)
        hands = [(now.hour % 12 + now.minute / 60, 12, 0.5, 5, "black"),
                 (now.minute + now.second / 60, 60, 0.75, 3, "black")]
        if clock["seconds"]:
            hands.append((now.second, 60, 0.85, 1, ORANGE))
        for val, div, length, w, col in hands:
            a = math.radians(val / div * 360 - 90)
            c.create_line(cx, cy, cx + r * length * math.cos(a),
                          cy + r * length * math.sin(a), fill=col, width=w)
        c.create_oval(cx - 4, cy - 4, cx + 4, cy + 4, fill="black")

    def tick(self):
        self._draw_clock()
        today = datetime.date.today()
        if today != self._cal_today:
            if self._cal_follow:
                self._cal_view = (today.year, today.month)
                self._cal_sel = today
            self.draw_calendar()
        self.after(1000, self.tick)

if __name__ == "__main__":
    # 既定は装飾なしで作業領域いっぱい (パネルが見えたまま)。
    # 試験・調整時は --windowed で通常ウィンドウ起動。
    App(maximized="--windowed" not in sys.argv).mainloop()
