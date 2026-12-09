"""YT Agent - desktop app. Double-click, fill in Settings once, press Start autopilot."""
import os
import queue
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
from tkinter import filedialog, messagebox, ttk  # noqa: E402

import yaml  # noqa: E402
from dotenv import load_dotenv, set_key  # noqa: E402

import main as cli  # noqa: E402
from ytagent.db import DB  # noqa: E402

load_dotenv(DATA / ".env", override=True)

# (label, config path, kind)  kind: text | entry | int | bool | list | (choices...)
FIELDS = [
    ("What is your channel about?", ("channel", "niche"), "text"),
    ("Tone of voice", ("channel", "tone"), "entry"),
    ("Language", ("channel", "language"), "entry"),
    ("Video type", ("video", "format"), ("short", "long")),
    ("Target length (seconds)", ("video", "target_seconds"), "int"),
    ("AI brain", ("llm", "provider"), ("gemini", "ollama")),
    ("Narrator voice", ("voice", "name"), "entry"),
    ("Privacy (if not scheduling)", ("upload", "privacy"), ("public", "unlisted", "private")),
    ("Schedule uploads", ("upload", "schedule"), "bool"),
    ("Timezone (e.g. Asia/Kolkata)", ("upload", "timezone"), "entry"),
    ("Publish times (24h, comma separated)", ("upload", "publish_times"), "list"),
    ("Autopilot run times (24h, comma separated)", ("daemon", "run_times"), "list"),
    ("Videos per run", ("limits", "videos_per_run"), "int"),
    ("Auto-reply to comments", ("growth", "auto_reply"), "bool"),
]


def load_cfg():
    return cli.load_cfg()


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("YT Agent - autonomous YouTube channel")
        self.geometry("900x720")
        self.busy = threading.Lock()
        self.stop_event = None
        self.vars = {}
        self._needs_refresh = False

        top = ttk.Notebook(self)
        top.pack(fill="both", expand=True, padx=8, pady=(8, 4))
        self._autopilot_tab(top)
        self._topics_tab(top)
        self._clip_tab(top)
        self._settings_tab(top)

        self.log = tk.Text(self, height=14, state="disabled", bg="#111", fg="#ddd", wrap="word")
        self.log.pack(fill="x", padx=8, pady=(0, 8))
        self.after(100, self._drain_log)
        self.after(500, self._startup_check)

    # ---------------- helpers ----------------
    def _drain_log(self):
        try:
            chunk = ""
            while True:
                chunk += LOGQ.get_nowait()
        except queue.Empty:
            pass
        if chunk:
            self.log.configure(state="normal")
            self.log.insert("end", chunk)
            self.log.see("end")
            self.log.configure(state="disabled")
        if self._needs_refresh:
            self._needs_refresh = False
            self.refresh_topics()
        self.after(100, self._drain_log)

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

    def _startup_check(self):
        cfg = load_cfg()
        if cfg["channel"]["niche"].startswith("DESCRIBE"):
            print("Welcome! Open the Settings tab: describe your channel, paste your two free keys, "
                  "import client_secret.json, then log in to YouTube.")
        for tool in ("ffmpeg", "ffprobe"):
            if not shutil.which(tool):
                print(f"WARNING: {tool} not found")
        self.refresh_topics()

    # ---------------- autopilot tab ----------------
    def _autopilot_tab(self, nb):
        f = ttk.Frame(nb, padding=12)
        nb.add(f, text="Autopilot")
        ttk.Label(f, text="Autopilot makes and uploads videos on your schedule, plans new topics from "
                          "what performs, and reviews stats weekly.\nKeep this app open (and the PC on).",
                  justify="left").pack(anchor="w", pady=(0, 10))
        row = ttk.Frame(f)
        row.pack(anchor="w", pady=4)
        self.btn_start = ttk.Button(row, text="Start autopilot", command=self.start_autopilot)
        self.btn_start.pack(side="left", padx=(0, 6))
        self.btn_stop = ttk.Button(row, text="Stop autopilot", command=self.stop_autopilot, state="disabled")
        self.btn_stop.pack(side="left")
        self.status = ttk.Label(f, text="Autopilot: OFF")
        self.status.pack(anchor="w", pady=4)
        ttk.Separator(f).pack(fill="x", pady=10)
        ttk.Label(f, text="Manual actions").pack(anchor="w")
        r2 = ttk.Frame(f)
        r2.pack(anchor="w", pady=4)
        ttk.Button(r2, text="Make video only (no upload)", command=self.make_only).pack(side="left", padx=(0, 6))
        ttk.Button(r2, text="Make + upload next video now", command=self.run_now).pack(side="left", padx=(0, 6))
        ttk.Button(r2, text="Weekly review (stats, plan, comments)", command=self.weekly).pack(side="left")
        r3 = ttk.Frame(f)
        r3.pack(anchor="w", pady=4)
        ttk.Button(r3, text="Open videos folder", command=self.open_output).pack(side="left")

    def start_autopilot(self):
        if self.stop_event:
            return
        import schedule
        cfg = load_cfg()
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
        self.btn_start.configure(state="disabled")
        self.btn_stop.configure(state="normal")
        self.status.configure(text=f"Autopilot: ON  (runs daily at {', '.join(cfg['daemon']['run_times'])})")
        print("Autopilot started.")

    def stop_autopilot(self):
        if self.stop_event:
            self.stop_event.set()
            self.stop_event = None
        self.btn_start.configure(state="normal")
        self.btn_stop.configure(state="disabled")
        self.status.configure(text="Autopilot: OFF")
        print("Autopilot stopped.")

    def run_now(self):
        self.run_bg("Make + upload", lambda: cli.cmd_run(load_cfg(), DB(), 1))

    def make_only(self):
        def fn():
            from ytagent import pipeline
            db = DB()
            row = db.next_pending()
            if not row:
                print("Queue is empty - add a topic first.")
                return
            pipeline.make_video(row["topic"], load_cfg(), row["id"])
            print("Video saved in the videos folder (not uploaded, topic stays queued).")
        self.run_bg("Make video", fn)

    def weekly(self):
        self.run_bg("Weekly review", lambda: cli.cmd_weekly(load_cfg(), DB()))

    def open_output(self):
        out = DATA / "output"
        out.mkdir(exist_ok=True)
        if hasattr(os, "startfile"):
            os.startfile(out)  # noqa
        else:
            webbrowser.open(out.as_uri())

    # ---------------- topics tab ----------------
    def _topics_tab(self, nb):
        f = ttk.Frame(nb, padding=12)
        nb.add(f, text="Topics")
        ttk.Label(f, text="Paste topics (one per line). Autopilot works through them in order "
                          "and asks the AI for more when the queue runs low.").pack(anchor="w")
        self.topic_box = tk.Text(f, height=4)
        self.topic_box.pack(fill="x", pady=4)
        row = ttk.Frame(f)
        row.pack(anchor="w", pady=2)
        ttk.Button(row, text="Add to queue", command=self.add_topics).pack(side="left", padx=(0, 6))
        ttk.Button(row, text="Ask AI for more topics", command=self.plan).pack(side="left", padx=(0, 6))
        ttk.Button(row, text="Refresh", command=self.refresh_topics).pack(side="left")
        cols = ("id", "status", "topic", "link")
        self.tree = ttk.Treeview(f, columns=cols, show="headings", height=14)
        for c, w in zip(cols, (40, 80, 480, 220)):
            self.tree.heading(c, text=c.title())
            self.tree.column(c, width=w, anchor="w")
        self.tree.pack(fill="both", expand=True, pady=6)
        self.tree.bind("<Double-1>", self._open_link)

    def plan(self):
        def fn():
            from ytagent import growth
            print("Added:", growth.plan_topics(DB(), load_cfg()))
        self.run_bg("Plan topics", fn)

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
        self.tree.delete(*self.tree.get_children())
        for r in rows:
            link = f"https://youtu.be/{r['video_id']}" if r["video_id"] else ""
            self.tree.insert("", "end", values=(r["id"], r["status"], r["topic"], link))

    def _open_link(self, _):
        sel = self.tree.selection()
        if sel:
            link = self.tree.item(sel[0])["values"][3]
            if link:
                webbrowser.open(link)

    # ---------------- clip tab ----------------
    def _clip_tab(self, nb):
        f = ttk.Frame(nb, padding=12)
        nb.add(f, text="Clipper")
        ttk.Label(f, text="Cut vertical Shorts from a long video. Only use videos you own or have "
                          "permission to reuse.", justify="left").pack(anchor="w")
        self.clip_url = ttk.Entry(f, width=80)
        self.clip_url.pack(anchor="w", pady=6)
        row = ttk.Frame(f)
        row.pack(anchor="w")
        ttk.Label(row, text="How many clips:").pack(side="left")
        self.clip_n = ttk.Spinbox(row, from_=1, to=10, width=4)
        self.clip_n.set(3)
        self.clip_n.pack(side="left", padx=6)
        self.clip_up = tk.BooleanVar(value=False)
        ttk.Checkbutton(row, text="Upload them too", variable=self.clip_up).pack(side="left", padx=6)
        ttk.Button(f, text="Make clips", command=self.make_clips).pack(anchor="w", pady=8)

    def make_clips(self):
        url, n, up = self.clip_url.get().strip(), int(self.clip_n.get()), self.clip_up.get()
        if not url:
            return
        self.run_bg("Clipper", lambda: cli.cmd_clip(load_cfg(), DB(), url, n, up))

    # ---------------- settings tab ----------------
    def _settings_tab(self, nb):
        f = ttk.Frame(nb, padding=12)
        nb.add(f, text="Settings")
        cfg = load_cfg()
        r = 0
        for label, path, kind in FIELDS:
            ttk.Label(f, text=label).grid(row=r, column=0, sticky="nw", pady=3, padx=(0, 10))
            val = cfg
            for k in path:
                val = val[k]
            if kind == "text":
                w = tk.Text(f, height=3, width=60)
                w.insert("1.0", val)
            elif kind == "bool":
                w = tk.BooleanVar(value=bool(val))
                ttk.Checkbutton(f, variable=w).grid(row=r, column=1, sticky="w")
            elif isinstance(kind, tuple):
                w = ttk.Combobox(f, values=kind, state="readonly", width=20)
                w.set(val)
            else:
                w = ttk.Entry(f, width=62)
                w.insert(0, ", ".join(val) if kind == "list" else str(val))
            if kind != "bool":
                w.grid(row=r, column=1, sticky="w", pady=3)
            self.vars[path] = (w, kind)
            r += 1
        ttk.Separator(f).grid(row=r, column=0, columnspan=2, sticky="ew", pady=8)
        r += 1
        self.keys = {}
        for label, env in (("Gemini API key (free)", "GEMINI_API_KEY"), ("Pexels API key (free)", "PEXELS_API_KEY")):
            ttk.Label(f, text=label).grid(row=r, column=0, sticky="w", pady=3)
            e = ttk.Entry(f, width=62, show="*")
            e.insert(0, os.environ.get(env, ""))
            e.grid(row=r, column=1, sticky="w")
            self.keys[env] = e
            r += 1
        btns = ttk.Frame(f)
        btns.grid(row=r, column=0, columnspan=2, sticky="w", pady=10)
        ttk.Button(btns, text="Save settings", command=self.save_settings).pack(side="left", padx=(0, 6))
        ttk.Button(btns, text="Import client_secret.json", command=self.import_secret).pack(side="left", padx=(0, 6))
        ttk.Button(btns, text="Log in to YouTube", command=self.login).pack(side="left")

    def save_settings(self):
        cfg = load_cfg()
        for path, (w, kind) in self.vars.items():
            if kind == "text":
                v = w.get("1.0", "end").strip()
            elif kind == "bool":
                v = bool(w.get())
            else:
                v = w.get().strip()
                if kind == "int":
                    v = int(v)
                elif kind == "list":
                    v = [x.strip() for x in v.split(",") if x.strip()]
            d = cfg
            for k in path[:-1]:
                d = d[k]
            d[path[-1]] = v
        with open("config.yaml", "w", encoding="utf-8") as fh:
            yaml.safe_dump(cfg, fh, sort_keys=False, allow_unicode=True)
        for env, e in self.keys.items():
            val = e.get().strip()
            set_key(str(DATA / ".env"), env, val)
            os.environ[env] = val
        print("Settings saved.")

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


if __name__ == "__main__":
    App().mainloop()
