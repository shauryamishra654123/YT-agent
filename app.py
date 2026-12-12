"""YT Agent - desktop app (dark studio UI). Double-click, fill in Settings once, press Start autopilot."""
import os
import queue
import re
import shutil
import sys
import threading
import traceback
import webbrowser
from pathlib import Path

# ---------- environment bootstrap (must run before the rest of the app is imported) ----------
BASE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
_appdata = os.environ.get("APPDATA")
DATA = (Path(_appdata) / "YTAgent") if _appdata else (Path.home() / ".ytagent")
DATA.mkdir(parents=True, exist_ok=True)
os.chdir(DATA)  # all relative paths (config.yaml, state.db, token.json, output/) live here
os.environ["PATH"] = str(BASE) + os.pathsep + os.environ.get("PATH", "")  # bundled ffmpeg
if not (DATA / "config.yaml").exists():
    shutil.copy(BASE / "config.yaml", DATA / "config.yaml")
(DATA / ".env").touch(exist_ok=True)

LOGQ = queue.Queue()
LOGFILE = DATA / "app.log"
try:  # keep the log file small
    if LOGFILE.exists() and LOGFILE.stat().st_size > 1_000_000:
        LOGFILE.write_text(LOGFILE.read_text(encoding="utf-8", errors="ignore")[-300_000:], encoding="utf-8")
except OSError:
    pass


class _QueueWriter:
    def write(self, s):
        if s:
            LOGQ.put(s)

    def flush(self):
        pass

    def isatty(self):
        return False


sys.stdout = sys.stderr = _QueueWriter()  # a windowed exe has no console, so show output in the app

import tkinter as tk  # noqa: E402
from tkinter import filedialog, messagebox  # noqa: E402

import customtkinter as ctk  # noqa: E402
import yaml  # noqa: E402
from dotenv import load_dotenv, set_key  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

import main as cli  # noqa: E402
from ytagent.db import DB  # noqa: E402

load_dotenv(DATA / ".env", override=True)

import socket  # noqa: E402

_instance_lock = socket.socket()
try:
    _instance_lock.bind(("127.0.0.1", 48653))
except OSError:
    _r = tk.Tk()
    _r.withdraw()
    messagebox.showinfo("YT Agent", "YT Agent is already running. Check your taskbar.")
    sys.exit(0)

# ---------------- design tokens (from the Stitch "YT Agent Dark Studio" design system) ----------------
C = dict(
    bg="#0B0D12", lowest="#080A0E", low="#10131A", card="#151922", high="#1C212C", highest="#242A38",
    text="#F1F3F9", muted="#949CAE", outline="#6E768A", line="#262C3A",
    red="#D92308", orange="#FF6B00", accent="#E8420A",
    q_bg="#1E2330", q_fg="#949CAE", m_bg="#13294B", m_fg="#60A5FA",
    s_bg="#0E2E22", s_fg="#34D399", e_bg="#3B1519", e_fg="#F87171",
)
FONT = "Segoe UI"
MONO = "Consolas"
BADGES = {"queued": ("q_bg", "q_fg"), "making": ("m_bg", "m_fg"), "made": ("m_bg", "m_fg"),
          "uploaded": ("s_bg", "s_fg"), "failed": ("e_bg", "e_fg")}
VOICES = ["en-US-GuyNeural", "en-US-AriaNeural", "en-US-JennyNeural", "en-GB-RyanNeural",
          "hi-IN-MadhurNeural", "hi-IN-SwaraNeural"]

ctk.set_appearance_mode("dark")


def font(size=14, weight="normal"):
    return ctk.CTkFont(family=FONT, size=size, weight=weight)


def fmt_num(n):
    n = int(n or 0)
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}K"
    return str(n)


def load_cfg():
    return cli.normalize(cli.load_cfg())


def card(master, **kw):
    return ctk.CTkFrame(master, fg_color=C["card"], corner_radius=14, border_width=1,
                        border_color=C["line"], **kw)


def label(master, text, size=14, weight="normal", color=None, **kw):
    return ctk.CTkLabel(master, text=text, font=font(size, weight), text_color=color or C["text"],
                        anchor="w", **kw)


def secondary_button(master, text, command, width=0):
    return ctk.CTkButton(master, text=text, command=command, height=40, corner_radius=10, width=width or 0,
                         fg_color=C["card"], hover_color=C["high"], border_width=1, border_color=C["line"],
                         text_color=C["text"], font=font(14, "bold"))


def entry(master, width=320, placeholder="", show=None):
    kw = {"show": show} if show else {}
    return ctk.CTkEntry(master, width=width, height=38, corner_radius=10, fg_color=C["low"],
                        border_color=C["line"], border_width=1, text_color=C["text"],
                        placeholder_text=placeholder, placeholder_text_color=C["muted"], font=font(14), **kw)


def textbox(master, height=90, **kw):
    return ctk.CTkTextbox(master, height=height, corner_radius=10, fg_color=C["low"], border_width=1,
                          border_color=C["line"], text_color=C["text"], font=font(14), **kw)


def option(master, values, width=220, command=None):
    return ctk.CTkOptionMenu(master, values=values, width=width, height=38, corner_radius=10,
                             fg_color=C["low"], button_color=C["high"], button_hover_color=C["highest"],
                             text_color=C["text"], dropdown_fg_color=C["card"],
                             dropdown_hover_color=C["high"], dropdown_text_color=C["text"],
                             font=font(14), dropdown_font=font(14), command=command)


# ---------------- gradient primary button (red -> orange, rendered with PIL) ----------------
def _pil_font(size, bold=True):
    names = (["segoeuib.ttf"] if bold else []) + ["segoeui.ttf", "DejaVuSans-Bold.ttf", "arialbd.ttf", "Arial.ttf"]
    for n in names:
        try:
            return ImageFont.truetype(n, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


class GradButton(ctk.CTkButton):
    SCALE = 3

    def __init__(self, master, text, command, icon=None, height=44, pad=24, min_width=0):
        self._txt, self._icon, self._gh, self._pad, self._minw = text, icon, height, pad, min_width
        self._gw = self._measure()
        super().__init__(master, text="", command=command, width=self._gw, height=height, corner_radius=0,
                         border_width=0, fg_color="transparent", hover=False, image=self._img(False))
        self.bind("<Enter>", lambda e: self.configure(image=self._img(True)))
        self.bind("<Leave>", lambda e: self.configure(image=self._img(False)))

    def _measure(self):
        d = ImageDraw.Draw(Image.new("RGB", (4, 4)))
        tw = d.textlength(self._txt, font=_pil_font(15))
        iw = 26 if self._icon else 0
        return max(self._minw, int(self._pad * 2 + iw + tw))

    def set(self, text, icon=None):
        self._txt, self._icon = text, icon
        self._gw = self._measure()
        self.configure(width=self._gw, image=self._img(False))

    def _img(self, hover):
        s, w, h = self.SCALE, self._gw, self._gh
        W, H = w * s, h * s
        c1, c2 = ((240, 60, 25), (255, 130, 20)) if hover else ((217, 35, 8), (255, 107, 0))
        grad = Image.new("RGB", (W, H))
        gd = ImageDraw.Draw(grad)
        for x in range(W):
            t = x / max(1, W - 1)
            gd.line([(x, 0), (x, H)], fill=tuple(int(c1[i] + (c2[i] - c1[i]) * t) for i in range(3)))
        mask = Image.new("L", (W, H), 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, W - 1, H - 1], radius=10 * s, fill=255)
        img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        img.paste(grad, (0, 0), mask)
        d = ImageDraw.Draw(img)
        f = _pil_font(15 * s)
        tw = d.textlength(self._txt, font=f)
        iw = 26 * s if self._icon else 0
        x0 = (W - (iw + tw)) / 2
        cy = H / 2
        if self._icon == "play":
            d.polygon([(x0, cy - 8 * s), (x0, cy + 8 * s), (x0 + 14 * s, cy)], fill="white")
        elif self._icon == "stop":
            d.rounded_rectangle([x0, cy - 7 * s, x0 + 14 * s, cy + 7 * s], radius=2 * s, fill="white")
        elif self._icon == "plus":
            d.rectangle([x0 + 6 * s, cy - 8 * s, x0 + 9 * s, cy + 8 * s], fill="white")
            d.rectangle([x0 - 2 * s, cy - 1.5 * s, x0 + 17 * s, cy + 1.5 * s], fill="white")
        d.text((x0 + iw, cy), self._txt, font=f, fill="white", anchor="lm")
        ci = ctk.CTkImage(light_image=img, dark_image=img, size=(w, h))
        self._keep = ci
        return ci


class App(ctk.CTk):
    def __init__(self):
        super().__init__(fg_color=C["bg"])
        self.title("YT Agent")
        self.geometry("1180x800")
        self.minsize(1020, 700)
        self.busy = threading.Lock()
        self.stop_event = None
        self.getters = {}
        self._needs_refresh = False
        self._pulse_on = False
        self._idle_job = None
        self._log_open = True
        self.pages = {}
        self.nav = {}

        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self._build_sidebar()

        right = ctk.CTkFrame(self, fg_color=C["bg"], corner_radius=0)
        right.grid(row=0, column=1, sticky="nsew")
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(0, weight=1)
        host = ctk.CTkFrame(right, fg_color=C["bg"], corner_radius=0)
        host.grid(row=0, column=0, sticky="nsew", padx=28, pady=(22, 8))
        host.grid_columnconfigure(0, weight=1)
        host.grid_rowconfigure(0, weight=1)
        for name in ("Autopilot", "Topics", "Clipper", "Settings"):
            pg = ctk.CTkFrame(host, fg_color=C["bg"], corner_radius=0)
            pg.grid(row=0, column=0, sticky="nsew")
            pg.grid_columnconfigure(0, weight=1)
            self.pages[name] = pg
        self._build_autopilot(self.pages["Autopilot"])
        self._build_topics(self.pages["Topics"])
        self._build_clipper(self.pages["Clipper"])
        self._build_settings(self.pages["Settings"])
        self._build_log(right)
        self.select("Autopilot")

        self.report_callback_exception = lambda et, ev, tb: print(
            "Window error (the app keeps running):\n" + "".join(traceback.format_exception(et, ev, tb)))
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(100, self._drain_log)
        self.after(500, self._startup_check)
        self.after(600, self._pulse)

    def _on_close(self):
        if self.busy.locked() and not messagebox.askyesno(
                "YT Agent", "A video is still being made or uploaded. Quit anyway?\n"
                            "(It will be restarted from the queue next time.)"):
            return
        if self.stop_event:
            self.stop_event.set()
        self.destroy()

    # ================= layout pieces =================
    def _header(self, page, title, subtitle):
        h = ctk.CTkFrame(page, fg_color="transparent")
        h.grid(row=0, column=0, sticky="ew", pady=(0, 16))
        label(h, title, 24, "bold").pack(anchor="w")
        label(h, subtitle, 13, color=C["muted"]).pack(anchor="w", pady=(2, 0))

    def _build_sidebar(self):
        sb = ctk.CTkFrame(self, width=220, fg_color=C["low"], corner_radius=0, border_width=0)
        sb.grid(row=0, column=0, sticky="nsew")
        sb.grid_propagate(False)
        sb.grid_columnconfigure(0, weight=1)
        sb.grid_rowconfigure(2, weight=1)
        brand = ctk.CTkFrame(sb, fg_color="transparent")
        brand.grid(row=0, column=0, sticky="w", padx=18, pady=(22, 20))
        logo = ctk.CTkLabel(brand, text="▶", width=32, height=32, corner_radius=8, fg_color=C["red"],
                            text_color="white", font=font(13, "bold"))
        logo.pack(side="left")
        label(brand, "YT Agent", 16, "bold").pack(side="left", padx=10)
        nav = ctk.CTkFrame(sb, fg_color="transparent")
        nav.grid(row=1, column=0, sticky="ew", padx=12)
        for name, glyph in (("Autopilot", "⚡"), ("Topics", "☰"), ("Clipper", "✂"), ("Settings", "⚙")):
            b = ctk.CTkButton(nav, text=f"  {glyph}   {name}", anchor="w", height=40, corner_radius=10,
                              fg_color="transparent", hover_color=C["card"], text_color=C["muted"],
                              border_width=1, border_color=C["low"], font=font(14, "bold"),
                              command=lambda n=name: self.select(n))
            b.pack(fill="x", pady=2)
            self.nav[name] = b
        bottom = ctk.CTkFrame(sb, fg_color="transparent")
        bottom.grid(row=3, column=0, sticky="ew", padx=14, pady=16)
        ctk.CTkFrame(bottom, height=1, fg_color=C["line"]).pack(fill="x", pady=(0, 12))
        self.pill = ctk.CTkFrame(bottom, fg_color=C["q_bg"], corner_radius=10)
        self.pill.pack(fill="x")
        self.pill_dot = ctk.CTkLabel(self.pill, text="●", font=font(11), text_color=C["q_fg"], width=14)
        self.pill_dot.pack(side="left", padx=(12, 4), pady=9)
        self.pill_txt = ctk.CTkLabel(self.pill, text="Autopilot: OFF", font=font(12, "bold"),
                                     text_color=C["q_fg"])
        self.pill_txt.pack(side="left")
        self.yt_pill = ctk.CTkFrame(bottom, fg_color=C["card"], corner_radius=10)
        self.yt_pill.pack(fill="x", pady=(8, 0))
        self.yt_dot = ctk.CTkLabel(self.yt_pill, text="●", font=font(11), text_color=C["q_fg"], width=14)
        self.yt_dot.pack(side="left", padx=(12, 4), pady=7)
        self.yt_txt = ctk.CTkLabel(self.yt_pill, text="YouTube: not connected", font=font(12),
                                   text_color=C["muted"])
        self.yt_txt.pack(side="left")

    def select(self, name):
        for n, b in self.nav.items():
            on = n == name
            b.configure(fg_color=C["high"] if on else "transparent",
                        text_color=C["text"] if on else C["muted"],
                        border_color=C["line"] if on else C["low"])
        self.pages[name].tkraise()
        if name == "Topics":
            self.refresh_topics()

    def _build_log(self, right):
        wrap = ctk.CTkFrame(right, fg_color=C["lowest"], corner_radius=12, border_width=1, border_color=C["line"])
        wrap.grid(row=1, column=0, sticky="ew", padx=28, pady=(0, 18))
        head = ctk.CTkFrame(wrap, fg_color="transparent")
        head.pack(fill="x", padx=14, pady=(8, 0))
        label(head, "Activity log", 13, "bold", C["muted"]).pack(side="left")
        self.log_btn = ctk.CTkButton(head, text="Hide", width=50, height=24, corner_radius=8,
                                     fg_color="transparent", hover_color=C["high"], text_color=C["muted"],
                                     font=font(12), command=self._toggle_log)
        self.log_btn.pack(side="right")
        ctk.CTkButton(head, text="Copy log", width=70, height=24, corner_radius=8, fg_color="transparent",
                      hover_color=C["high"], text_color=C["muted"], font=font(12),
                      command=self._copy_log).pack(side="right", padx=4)
        self.log = ctk.CTkTextbox(wrap, height=110, fg_color=C["lowest"], border_width=0,
                                  text_color="#C9D1E3", font=ctk.CTkFont(family=MONO, size=12), wrap="word")
        self.log.pack(fill="x", padx=8, pady=(2, 8))
        self.log.configure(state="disabled")

    def _copy_log(self):
        self.clipboard_clear()
        self.clipboard_append(self.log.get("1.0", "end"))
        print("(log copied to the clipboard)")

    def _toggle_log(self):
        if self._log_open:
            self.log.pack_forget()
            self.log_btn.configure(text="Show")
        else:
            self.log.pack(fill="x", padx=8, pady=(2, 8))
            self.log_btn.configure(text="Hide")
        self._log_open = not self._log_open

    # ================= Autopilot page =================
    def _build_autopilot(self, p):
        self._header(p, "Autopilot", "Automated scripting, voiceover, rendering, and YouTube publishing.")
        hero = card(p)
        hero.grid(row=1, column=0, sticky="ew", pady=(0, 16))
        hero.grid_columnconfigure(0, weight=1)
        left = ctk.CTkFrame(hero, fg_color="transparent")
        left.grid(row=0, column=0, sticky="w", padx=24, pady=22)
        label(left, "Scheduled pipeline", 16, "bold").pack(anchor="w")
        self.sched_lbl = label(left, "", 14, color=C["muted"])
        self.sched_lbl.pack(anchor="w", pady=(4, 0))
        rt = ctk.CTkFrame(hero, fg_color="transparent")
        rt.grid(row=0, column=1, sticky="e", padx=24)
        self.live_dot = ctk.CTkLabel(rt, text="", font=font(14), text_color=C["s_fg"], width=18)
        self.live_dot.pack(side="left", padx=(0, 8))
        self.toggle_btn = GradButton(rt, "Start autopilot", self.toggle_autopilot, icon="play", height=46, pad=26)
        self.toggle_btn.pack(side="left")

        stats = ctk.CTkFrame(p, fg_color="transparent")
        stats.grid(row=2, column=0, sticky="ew", pady=(0, 16))
        self.stat = {}
        for col in (0, 2, 4):
            stats.grid_columnconfigure(col, weight=1, uniform="s")
        stats.grid_columnconfigure((1, 3), minsize=16)
        for i, (key, title) in enumerate((("up", "Videos uploaded"), ("q", "Queued topics"), ("v", "Total views"))):
            c = card(stats)
            c.grid(row=0, column=i * 2, sticky="nsew")
            label(c, title, 12, "bold", C["muted"]).pack(anchor="w", padx=22, pady=(18, 0))
            v = label(c, "0", 28, "bold")
            v.pack(anchor="w", padx=22, pady=(4, 18))
            self.stat[key] = v

        row = ctk.CTkFrame(p, fg_color="transparent")
        row.grid(row=3, column=0, sticky="w", pady=(0, 16))
        for text, cmd in (("Make video only", self.make_only), ("Make + upload now", self.run_now),
                          ("Weekly review", self.weekly), ("Check setup", self.check_setup),
                          ("Open videos folder", self.open_output)):
            secondary_button(row, text, cmd).pack(side="left", padx=(0, 10))

        prog = card(p)
        prog.grid(row=4, column=0, sticky="ew")
        top = ctk.CTkFrame(prog, fg_color="transparent")
        top.pack(fill="x", padx=22, pady=(18, 8))
        label(top, "Current run", 12, "bold", C["muted"]).pack(side="left")
        self.step_lbl = label(top, "Idle", 14, "bold")
        self.step_lbl.pack(side="right")
        self.bar = ctk.CTkProgressBar(prog, height=8, corner_radius=4, fg_color=C["highest"],
                                      progress_color=C["accent"])
        self.bar.pack(fill="x", padx=22, pady=(0, 20))
        self.bar.set(0)

    def toggle_autopilot(self):
        if self.stop_event:
            self.stop_autopilot()
        else:
            self.start_autopilot()

    def start_autopilot(self):
        if self.stop_event:
            return
        import schedule
        cfg = load_cfg()
        problems = cli.validate_cfg(cfg)
        if problems:
            messagebox.showerror("Fix settings first", "\n".join(problems))
            return
        self.stop_event = threading.Event()
        stop = self.stop_event
        sched = schedule.Scheduler()

        def job_run():
            self.run_bg("Scheduled run", lambda: cli.cmd_run(load_cfg(), DB()), quiet_if_busy=True)

        def job_weekly():
            self.run_bg("Weekly review", lambda: cli.cmd_weekly(load_cfg(), DB()), quiet_if_busy=True)

        for t in cfg["daemon"]["run_times"]:
            sched.every().day.at(t.strip()).do(job_run)
        sched.every().sunday.at("20:00").do(job_weekly)

        def loop():
            while not stop.is_set():
                sched.run_pending()
                stop.wait(20)

        threading.Thread(target=loop, daemon=True).start()
        self.toggle_btn.set("Stop autopilot", "stop")
        self._set_pill(True)
        print("Autopilot started.")

    def stop_autopilot(self):
        if self.stop_event:
            self.stop_event.set()
            self.stop_event = None
        self.toggle_btn.set("Start autopilot", "play")
        self._set_pill(False)
        print("Autopilot stopped.")

    def _set_pill(self, on):
        bg, fg = (C["s_bg"], C["s_fg"]) if on else (C["q_bg"], C["q_fg"])
        self.pill.configure(fg_color=bg)
        self.pill_dot.configure(text_color=fg)
        self.pill_txt.configure(text="Autopilot: ON" if on else "Autopilot: OFF", text_color=fg)
        self.live_dot.configure(text="●" if on else "")

    def _pulse(self):
        if self.stop_event:
            self._pulse_on = not self._pulse_on
            col = C["s_fg"] if self._pulse_on else C["s_bg"]
            self.pill_dot.configure(text_color=col)
            self.live_dot.configure(text_color=col)
        self.after(700, self._pulse)

    def run_now(self):
        self.run_bg("Make + upload", lambda: cli.cmd_run(load_cfg(), DB(), 1))

    def make_only(self):
        def fn():
            from ytagent import pipeline
            db = DB()
            row = db.next_queued()
            if not row:
                print("No queued topic. Add one on the Topics page first.")
                return
            db.update(row["id"], status="making", error=None)
            try:
                meta = pipeline.make_video(row["topic"], load_cfg(), row["id"])
            except Exception as e:
                db.update(row["id"], status="failed", error=str(e)[:500])
                raise
            db.update(row["id"], status="made", title=meta["title"], path=meta["video"])
            print("Video saved in the videos folder. It will be uploaded on the next 'Make + upload'.")
        self.run_bg("Make video", fn)

    def check_setup(self):
        def fn():
            from ytagent import selfcheck
            selfcheck.run(load_cfg(), cli.validate_cfg)
        self.run_bg("Setup check", fn)

    def weekly(self):
        self.run_bg("Weekly review", lambda: cli.cmd_weekly(load_cfg(), DB()))

    def open_output(self):
        out = DATA / "output"
        out.mkdir(exist_ok=True)
        if hasattr(os, "startfile"):
            os.startfile(out)  # noqa
        else:
            webbrowser.open(out.as_uri())

    # ================= Topics page =================
    def _build_topics(self, p):
        self._header(p, "Topics", "Queue video ideas for automated scripting, rendering, and publishing.")
        p.grid_rowconfigure(3, weight=1)
        c = card(p)
        c.grid(row=1, column=0, sticky="ew", pady=(0, 14))
        label(c, "Paste topics, one per line", 12, "bold", C["muted"]).pack(anchor="w", padx=22, pady=(18, 6))
        self.topic_box = textbox(c, height=86)
        self.topic_box.pack(fill="x", padx=22)
        btns = ctk.CTkFrame(c, fg_color="transparent")
        btns.pack(anchor="w", padx=22, pady=(14, 20))
        GradButton(btns, "Add to queue", self.add_topics, icon="plus", height=42, pad=22).pack(side="left", padx=(0, 10))
        secondary_button(btns, "✦  Ask AI for more topics", self.plan).pack(side="left", padx=(0, 10))
        secondary_button(btns, "Retry failed", self.retry_failed).pack(side="left")

        self.search = entry(p, width=320, placeholder="Search topics...")
        self.search.grid(row=2, column=0, sticky="w", pady=(0, 10))
        self.search.bind("<KeyRelease>", lambda e: self.refresh_topics())

        tc = card(p)
        tc.grid(row=3, column=0, sticky="nsew")
        tc.grid_rowconfigure(0, weight=1)
        tc.grid_columnconfigure(0, weight=1)
        self.table = ctk.CTkScrollableFrame(tc, fg_color=C["card"], corner_radius=14,
                                            scrollbar_button_color=C["highest"],
                                            scrollbar_button_hover_color=C["outline"])
        self.table.grid(row=0, column=0, sticky="nsew", padx=2, pady=2)
        self.table.grid_columnconfigure(2, weight=1)

    def plan(self):
        def fn():
            from ytagent import growth
            print("Added:", growth.plan_topics(DB(), load_cfg()))
        self.run_bg("Plan topics", fn)

    def retry_failed(self):
        n = DB().retry_failed()
        print(f"{n} failed topic(s) put back in the queue.")
        self.refresh_topics()

    def add_topics(self):
        db = DB()
        for line in self.topic_box.get("1.0", "end").splitlines():
            if line.strip():
                print("added" if db.add_topic(line.strip()) else "duplicate", "-", line.strip())
        self.topic_box.delete("1.0", "end")
        self.refresh_topics()

    def refresh_topics(self):
        try:
            rows = DB().all_topics()
        except Exception:
            return
        self._update_stats(rows)
        q = self.search.get().strip().lower() if hasattr(self, "search") else ""
        if q:
            rows = [r for r in rows if q in (r["topic"] or "").lower() or q in (r["title"] or "").lower()]
        for w in self.table.winfo_children():
            w.destroy()
        for ci, h in enumerate(("#", "Status", "Topic", "Link")):
            ctk.CTkLabel(self.table, text=h, font=font(12, "bold"), text_color=C["muted"], anchor="w"
                         ).grid(row=0, column=ci, sticky="w", padx=14, pady=(10, 8))
        ctk.CTkFrame(self.table, height=1, fg_color=C["line"]).grid(row=1, column=0, columnspan=4, sticky="ew")
        for i, r in enumerate(rows[-300:]):
            gr = 2 + i * 2
            bg, fg = BADGES.get(r["status"], ("q_bg", "q_fg"))
            ctk.CTkLabel(self.table, text=str(r["id"]), font=font(13), text_color=C["muted"], anchor="w"
                         ).grid(row=gr, column=0, sticky="w", padx=14, pady=10)
            ctk.CTkLabel(self.table, text=f"  {r['status']}  ", font=font(12, "bold"), text_color=C[fg],
                         fg_color=C[bg], corner_radius=10, height=22
                         ).grid(row=gr, column=1, sticky="w", padx=14)
            ctk.CTkLabel(self.table, text=r["topic"], font=font(14), text_color=C["text"], anchor="w",
                         wraplength=420, justify="left").grid(row=gr, column=2, sticky="w", padx=14)
            if r["video_id"]:
                link = ctk.CTkLabel(self.table, text=f"youtu.be/{r['video_id']}", font=font(13),
                                    text_color=C["muted"], anchor="w", cursor="hand2")
                link.bind("<Button-1>", lambda e, v=r["video_id"]: webbrowser.open(f"https://youtu.be/{v}"))
                link.grid(row=gr, column=3, sticky="w", padx=14)
            ctk.CTkFrame(self.table, height=1, fg_color=C["line"]).grid(row=gr + 1, column=0, columnspan=4,
                                                                         sticky="ew")

    def _update_stats(self, rows=None):
        try:
            db = DB()
            rows = rows if rows is not None else db.all_topics()
            self.stat["up"].configure(text=str(sum(1 for r in rows if r["status"] == "uploaded")))
            self.stat["q"].configure(text=str(sum(1 for r in rows if r["status"] == "queued")))
            self.stat["v"].configure(text=fmt_num(sum(r["views"] or 0 for r in db.performance())))
        except Exception:
            pass

    # ================= Clipper page =================
    def _build_clipper(self, p):
        self._header(p, "Clipper", "Cut vertical Shorts from a long video, with captions.")
        c = card(p)
        c.grid(row=1, column=0, sticky="ew")
        label(c, "Video link", 12, "bold", C["muted"]).pack(anchor="w", padx=22, pady=(20, 6))
        self.clip_url = entry(c, width=640, placeholder="https://www.youtube.com/watch?v=...")
        self.clip_url.pack(anchor="w", padx=22)
        row = ctk.CTkFrame(c, fg_color="transparent")
        row.pack(anchor="w", padx=22, pady=(16, 0))
        label(row, "How many clips", 13, color=C["muted"]).pack(side="left", padx=(0, 10))
        self.clip_n = option(row, [str(i) for i in range(1, 11)], width=80)
        self.clip_n.set("3")
        self.clip_n.pack(side="left", padx=(0, 24))
        self.clip_up = tk.BooleanVar(value=False)
        ctk.CTkCheckBox(row, text="Upload them too", variable=self.clip_up, fg_color=C["accent"],
                        hover_color=C["red"], border_color=C["outline"], text_color=C["text"],
                        font=font(14)).pack(side="left")
        GradButton(c, "Make clips", self.make_clips, height=44, pad=28).pack(anchor="w", padx=22, pady=(20, 8))
        label(c, "Only use videos you own or have permission to reuse.", 12, color=C["muted"]
              ).pack(anchor="w", padx=22, pady=(0, 20))

    def make_clips(self):
        url, n, up = self.clip_url.get().strip(), int(self.clip_n.get()), self.clip_up.get()
        if not url:
            return
        self.run_bg("Clipper", lambda: cli.cmd_clip(load_cfg(), DB(), url, n, up))

    # ================= Settings page =================
    def _section(self, parent, title):
        c = card(parent)
        c.pack(fill="x", pady=(0, 14))
        label(c, title, 15, "bold").pack(anchor="w", padx=22, pady=(18, 6))
        inner = ctk.CTkFrame(c, fg_color="transparent")
        inner.pack(fill="x", padx=22, pady=(0, 18))
        inner.grid_columnconfigure(1, weight=1)
        inner._row = 0
        return inner

    def _row(self, inner, text, widget_fn):
        r = inner._row
        label(inner, text, 13, color=C["muted"]).grid(row=r, column=0, sticky="nw", pady=7, padx=(0, 20))
        w = widget_fn(inner)
        w.grid(row=r, column=1, sticky="w", pady=5)
        inner._row += 1
        return w

    def _build_settings(self, p):
        self._header(p, "Settings", "Everything the autopilot needs. Saved on this PC only.")
        p.grid_rowconfigure(1, weight=1)
        body = ctk.CTkScrollableFrame(p, fg_color=C["bg"], corner_radius=0,
                                      scrollbar_button_color=C["highest"],
                                      scrollbar_button_hover_color=C["outline"])
        body.grid(row=1, column=0, sticky="nsew")
        cfg = load_cfg()
        g = self.getters

        s = self._section(body, "Channel")
        w = self._row(s, "What is your channel about?", lambda m: textbox(m, height=74, width=520))
        w.insert("1.0", cfg["channel"]["niche"])
        g[("channel", "niche")] = lambda w=w: w.get("1.0", "end").strip()
        for key, lab in (("tone", "Tone of voice"), ("language", "Language")):
            w = self._row(s, lab, lambda m: entry(m, width=520))
            w.insert(0, cfg["channel"][key])
            g[("channel", key)] = lambda w=w: w.get().strip()

        s = self._section(body, "Video")
        self.fmt = self._row(s, "Video type", lambda m: ctk.CTkSegmentedButton(
            m, values=["short", "long"], command=self._on_format, selected_color=C["accent"],
            selected_hover_color=C["red"], unselected_color=C["low"], unselected_hover_color=C["high"],
            fg_color=C["low"], text_color=C["text"], font=font(13, "bold"), height=34))
        self.fmt.set(cfg["video"]["format"])
        g[("video", "format")] = lambda: self.fmt.get()
        holder = self._row(s, "Target length", lambda m: ctk.CTkFrame(m, fg_color="transparent"))
        self.len_slider = ctk.CTkSlider(holder, width=330, progress_color=C["accent"], button_color=C["text"],
                                        button_hover_color="white", fg_color=C["highest"],
                                        command=lambda v: self.len_lbl.configure(text=f"{int(v)} s"))
        self.len_slider.pack(side="left")
        self.len_lbl = label(holder, "", 14, "bold")
        self.len_lbl.pack(side="left", padx=14)
        self._on_format(cfg["video"]["format"], cfg["video"]["target_seconds"])
        g[("video", "target_seconds")] = lambda: int(self.len_slider.get())

        s = self._section(body, "Voice and AI")
        w = self._row(s, "AI brain", lambda m: option(m, ["gemini", "ollama"], width=220))
        w.set(cfg["llm"]["provider"])
        g[("llm", "provider")] = lambda w=w: w.get()
        cb = self._row(s, "Narrator voice", lambda m: ctk.CTkComboBox(
            m, values=VOICES, width=320, height=38, corner_radius=10, fg_color=C["low"], border_color=C["line"],
            button_color=C["high"], button_hover_color=C["highest"], dropdown_fg_color=C["card"],
            dropdown_hover_color=C["high"], dropdown_text_color=C["text"], text_color=C["text"], font=font(14)))
        cb.set(cfg["voice"]["name"])
        g[("voice", "name")] = lambda cb=cb: cb.get().strip()

        s = self._section(body, "Upload and schedule")
        w = self._row(s, "Privacy (if not scheduling)", lambda m: option(m, ["public", "unlisted", "private"], 220))
        w.set(cfg["upload"]["privacy"])
        g[("upload", "privacy")] = lambda w=w: w.get()
        for lab, path, as_list in (("Timezone (e.g. Asia/Kolkata)", ("upload", "timezone"), False),
                                   ("Publish times (24h, comma separated)", ("upload", "publish_times"), True),
                                   ("Autopilot run times (24h, comma separated)", ("daemon", "run_times"), True),
                                   ("Videos per run", ("limits", "videos_per_run"), False)):
            w = self._row(s, lab, lambda m: entry(m, width=320))
            val = cfg[path[0]][path[1]]
            w.insert(0, ", ".join(val) if as_list else str(val))
            if as_list:
                g[path] = lambda w=w: [x.strip() for x in w.get().split(",") if x.strip()]
            elif path[1] == "videos_per_run":
                g[path] = lambda w=w: int(w.get().strip() or 1)
            else:
                g[path] = lambda w=w: w.get().strip()
        for lab, path in (("Schedule uploads", ("upload", "schedule")), ("Auto-reply to comments", ("growth", "auto_reply"))):
            var = tk.BooleanVar(value=bool(cfg[path[0]][path[1]]))
            self._row(s, lab, lambda m, var=var: ctk.CTkSwitch(
                m, text="", variable=var, progress_color=C["accent"], button_color=C["text"], fg_color=C["highest"]))
            g[path] = lambda var=var: bool(var.get())

        s = self._section(body, "API keys")
        self.keys = {}
        for lab, env in (("Gemini API key (free)", "GEMINI_API_KEY"), ("Pixabay API key (free)", "PIXABAY_API_KEY"),
                         ("Pexels API key (optional)", "PEXELS_API_KEY")):
            holder = self._row(s, lab, lambda m: ctk.CTkFrame(m, fg_color="transparent"))
            e = entry(holder, width=380, show="•")
            e.insert(0, os.environ.get(env, ""))
            e.pack(side="left")
            eye = ctk.CTkButton(holder, text="Show", width=56, height=34, corner_radius=8, fg_color=C["high"],
                                hover_color=C["highest"], text_color=C["muted"], font=font(12))
            eye.configure(command=lambda e=e, b=eye: self._toggle_key(e, b))
            eye.pack(side="left", padx=8)
            self.keys[env] = e

        s = self._section(body, "YouTube account")
        bt = ctk.CTkFrame(s, fg_color="transparent")
        bt.grid(row=0, column=0, columnspan=2, sticky="w")
        secondary_button(bt, "Import client_secret.json", self.import_secret).pack(side="left", padx=(0, 10))
        secondary_button(bt, "Log in to YouTube", self.login).pack(side="left")

        bar = ctk.CTkFrame(p, fg_color=C["bg"], corner_radius=0)
        bar.grid(row=2, column=0, sticky="ew", pady=(10, 0))
        self.save_btn = GradButton(bar, "Save settings", self.save_settings, height=44, pad=30)
        self.save_btn.pack(anchor="e")
        self._refresh_sched_label(cfg)

    @staticmethod
    def _toggle_key(e, b):
        hidden = bool(e.cget("show"))
        e.configure(show="" if hidden else "•")
        b.configure(text="Hide" if hidden else "Show")

    def _on_format(self, fmt, value=None):
        lo, hi = (20, 60) if fmt == "short" else (120, 900)
        cur = int(value) if value is not None else int(self.len_slider.get())
        cur = min(max(cur, lo), hi)
        self.len_slider.configure(from_=lo, to=hi, number_of_steps=(hi - lo) // 5)
        self.len_slider.set(cur)
        self.len_lbl.configure(text=f"{cur} s")

    def _refresh_sched_label(self, cfg):
        self.sched_lbl.configure(text="Runs daily at " + ", ".join(cfg["daemon"]["run_times"]))

    def save_settings(self):
        try:
            cfg = load_cfg()
            for path, getter in self.getters.items():
                d = cfg
                for k in path[:-1]:
                    d = d[k]
                d[path[-1]] = getter()
            cli.normalize(cfg)
            problems = cli.validate_cfg(cfg)
            if problems:
                messagebox.showerror("Please fix", "\n".join(problems))
                return
            with open("config.yaml", "w", encoding="utf-8") as fh:
                yaml.safe_dump(cfg, fh, sort_keys=False, allow_unicode=True)
            for env, e in self.keys.items():
                val = e.get().strip()
                set_key(str(DATA / ".env"), env, val)
                os.environ[env] = val
        except Exception as ex:
            messagebox.showerror("Could not save", str(ex))
            return
        self._refresh_sched_label(cfg)
        print("Settings saved.")
        self.save_btn.set("Saved  ✓")
        self.after(1600, lambda: self.save_btn.set("Save settings"))

    def import_secret(self):
        p = filedialog.askopenfilename(title="Select client_secret.json", filetypes=[("JSON", "*.json")])
        if p:
            shutil.copy(p, DATA / "client_secret.json")
            print("client_secret.json imported.")

    def login(self):
        def fn():
            from ytagent import uploader
            uploader.get_service()
            print("Logged in to YouTube.")
        self.run_bg("YouTube login", fn)

    # ================= background tasks, log, progress =================
    def run_bg(self, name, fn, quiet_if_busy=False):
        if not self.busy.acquire(blocking=False):
            if not quiet_if_busy:
                messagebox.showinfo("Busy", "Something is already running. Wait for it to finish.")
            else:
                print(f"[skipped {name}: another task is running]")
            return

        def target():
            try:
                print(f"\n=== {name} ===")
                fn()
                print(f"=== {name}: finished ===")
            except Exception:
                print(f"=== {name}: ERROR ===\n{traceback.format_exc()}")
            finally:
                self.busy.release()
                self._needs_refresh = True  # the main thread picks this up (tk is not thread-safe)

        threading.Thread(target=target, daemon=True).start()

    def _drain_log(self):
        chunk = ""
        try:
            while True:
                chunk += LOGQ.get_nowait()
        except queue.Empty:
            pass
        if chunk:
            self.log.configure(state="normal")
            self.log.insert("end", chunk)
            self.log.see("end")
            self.log.configure(state="disabled")
            try:
                with open(LOGFILE, "a", encoding="utf-8") as fh:
                    fh.write(chunk)
            except OSError:
                pass
            self._progress(chunk)
        if self._needs_refresh:
            self._needs_refresh = False
            self.refresh_topics()
        self.after(100, self._drain_log)

    def _progress(self, chunk):
        step = None
        for line in chunk.splitlines():
            m = re.search(r"scene (\d+)/(\d+)", line)
            if "writing script" in line:
                step = ("Writing script", 0.08)
            elif m:
                i, n = int(m.group(1)), int(m.group(2))
                step = (f"Voiceover and footage ({i}/{n})", 0.1 + 0.65 * i / max(1, n))
            elif "assembling" in line:
                step = ("Rendering video", 0.82)
            elif "done ->" in line:
                step = ("Video ready", 0.9)
            elif "uploading..." in line:
                step = ("Uploading to YouTube", 0.94)
            elif "uploaded:" in line:
                step = ("Uploaded", 1.0)
            elif "FAILED" in line or ": ERROR" in line:
                step = ("Failed - see log", 0.0)
            elif ": finished ===" in line:
                if self._idle_job:
                    self.after_cancel(self._idle_job)
                self._idle_job = self.after(4000, lambda: (self.step_lbl.configure(text="Idle"), self.bar.set(0)))
        if step:
            self.step_lbl.configure(text=step[0])
            self.bar.set(step[1])

    def _tick(self):
        self._update_stats()
        ok = os.path.exists("token.json")
        self.yt_dot.configure(text_color=C["s_fg"] if ok else C["e_fg"])
        self.yt_txt.configure(text="YouTube: connected" if ok else "YouTube: not connected")
        self.after(5000, self._tick)

    def _startup_check(self):
        cfg = load_cfg()
        if cfg["channel"]["niche"].startswith("DESCRIBE"):
            print("Welcome! Open Settings: describe your channel, paste your free keys, "
                  "import client_secret.json, then log in to YouTube.")
            self.select("Settings")
        for tool in ("ffmpeg", "ffprobe"):
            if not shutil.which(tool):
                print(f"WARNING: {tool} not found")
        try:
            n = DB().reset_stuck()
            if n:
                print(f"Recovered {n} topic(s) that were interrupted last time; they are back in the queue.")
        except Exception as e:
            print("Could not read the topics database:", e)
        self.refresh_topics()
        self._tick()


if __name__ == "__main__":
    App().mainloop()
