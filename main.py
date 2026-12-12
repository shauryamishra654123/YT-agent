import argparse
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path

import yaml
from dotenv import load_dotenv

from ytagent.db import DB

load_dotenv()

_TIME = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")


# ---------------- settings: defaults merged in, validated, never crash on a bad file ----------------
def _base():
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))


def _merge(defaults, user):
    out = dict(defaults)
    for k, v in (user or {}).items():
        out[k] = _merge(defaults[k], v) if isinstance(v, dict) and isinstance(defaults.get(k), dict) else v
    return out


def load_cfg():
    with open(_base() / "config.yaml", encoding="utf-8") as fh:
        defaults = yaml.safe_load(fh)
    user = {}
    try:
        with open("config.yaml", encoding="utf-8") as fh:
            user = yaml.safe_load(fh) or {}
        if not isinstance(user, dict):
            raise yaml.YAMLError("not a mapping")
    except FileNotFoundError:
        pass
    except yaml.YAMLError:
        shutil.copy("config.yaml", "config.broken.yaml")
        print("config.yaml was damaged. A copy was saved as config.broken.yaml and defaults were restored.")
        user = {}
    return _merge(defaults, user)


def norm_time(t):
    m = _TIME.match(str(t).strip())
    return f"{int(m.group(1)):02d}:{m.group(2)}" if m else str(t).strip()


def validate_cfg(cfg):
    """Returns a list of plain-language problems (empty list = fine)."""
    from zoneinfo import ZoneInfo
    bad = []
    try:
        ZoneInfo(str(cfg["upload"]["timezone"]))
    except Exception:
        bad.append(f"Timezone '{cfg['upload']['timezone']}' is not valid. Use a name like Asia/Kolkata or UTC.")
    for label, key in (("Publish times", ("upload", "publish_times")), ("Autopilot run times", ("daemon", "run_times"))):
        times = cfg[key[0]][key[1]]
        if not isinstance(times, list) or not times:
            bad.append(f"{label}: enter at least one time like 09:00.")
        else:
            for t in times:
                if not _TIME.match(str(t).strip()):
                    bad.append(f"{label}: '{t}' is not a valid 24-hour time (use HH:MM, like 18:30).")
    try:
        n = int(cfg["limits"]["videos_per_run"])
        if not 1 <= n <= 10:
            bad.append("Videos per run must be between 1 and 10.")
    except (TypeError, ValueError):
        bad.append("Videos per run must be a number.")
    if cfg["llm"]["provider"] not in ("gemini", "ollama"):
        bad.append("AI brain must be gemini or ollama.")
    if cfg["video"]["format"] not in ("short", "long"):
        bad.append("Video type must be short or long.")
    return bad


def normalize(cfg):
    for key in (("upload", "publish_times"), ("daemon", "run_times")):
        cfg[key[0]][key[1]] = [norm_time(t) for t in cfg[key[0]][key[1]]]
    return cfg


# ---------------- tasks ----------------
def _load_meta(cfg, tid):
    try:
        meta = json.loads((Path(cfg["paths"]["output"]) / f"{tid:04d}" / "meta.json").read_text(encoding="utf-8"))
        return meta if Path(meta["video"]).exists() else None
    except Exception:
        return None


def process(db, cfg, row, yt):
    """Make (if needed) and upload one topic. Returns 'stop' when the whole run should stop."""
    from ytagent import uploader, util
    tid = row["id"]
    meta = _load_meta(cfg, tid) if row["status"] == "made" else None
    if row["status"] == "made" and meta is None:
        print(f"[{tid}] the saved video files are missing, making it again")
        db.update(tid, status="queued")

    if meta is None:
        from ytagent import pipeline
        db.update(tid, status="making", error=None)
        try:
            meta = pipeline.make_video(row["topic"], cfg, tid)
            db.update(tid, status="made", title=meta["title"], path=meta["video"])
        except Exception as e:
            db.update(tid, status="failed", error=str(e)[:500])
            print(f"[{tid}] FAILED while making: {e}")
            if util.hint(e):
                print(f"      What to do: {util.hint(e)}")
            return "stop" if "No internet" in str(e) else None

    try:
        print(f"[{tid}] uploading...")
        slot = uploader.next_slot(db, cfg) if cfg["upload"]["schedule"] else None
        vid = uploader.upload(yt(), meta, cfg, slot)
        db.update(tid, status="uploaded", video_id=vid, scheduled_at=slot.isoformat() if slot else None, error=None)
    except uploader.StopRun as e:
        db.update(tid, error=f"upload: {str(e)[:450]}")
        print(f"[{tid}] upload stopped: {e}")
        print("      The video is saved and will upload on the next run.")
        return "stop"
    except Exception as e:
        n = db.bump_attempts(tid)
        db.update(tid, error=f"upload: {str(e)[:450]}")
        print(f"[{tid}] upload failed (attempt {n}/3): {e}")
        if util.hint(e):
            print(f"      What to do: {util.hint(e)}")
        if n >= 3:
            db.update(tid, status="failed")
            print(f"[{tid}] marked as failed after 3 attempts. Use 'Retry failed' on the Topics page to try again.")
    return None


def cmd_run(cfg, db, limit=None):
    from ytagent import growth, uploader, util
    problems = validate_cfg(cfg)
    if problems:
        print("Fix these settings first:")
        for p in problems:
            print("  -", p)
        return
    if cfg["llm"]["provider"] == "gemini" and not os.environ.get("GEMINI_API_KEY", "").strip():
        print("The Gemini key is empty. Paste it in Settings and click Save settings.")
        return
    if not util.net_ok():
        print("No internet connection. Skipping this run.")
        return
    svc = {}

    def yt():
        if "yt" not in svc:
            svc["yt"] = uploader.get_service(interactive=False)  # never pops up a login window in the background
        return svc["yt"]

    if db.queued_count() < cfg["limits"]["min_queue"]:
        try:
            print("queue low -> planning topics:", growth.plan_topics(db, cfg))
        except Exception as e:
            print("planning failed:", str(e)[:300])
    tried = set()
    for _ in range(limit or cfg["limits"]["videos_per_run"]):
        row = db.next_pending(exclude=tried)
        if not row:
            print("queue empty - add topics on the Topics page")
            break
        tried.add(row["id"])
        if process(db, cfg, row, yt) == "stop":
            break


def cmd_weekly(cfg, db):
    from ytagent import growth, uploader
    yt = uploader.get_service(interactive=False)
    perf = growth.refresh_stats(yt, db)
    print("\nTop videos:")
    for r in perf[:5]:
        print(f"  {r['views']:>8} views  {r['title']}")
    try:
        print("new topics:", growth.plan_topics(db, cfg))
    except Exception as e:
        print("planning failed:", str(e)[:300])
    try:
        growth.engage(yt, db, cfg)
    except Exception as e:
        print("comment check failed:", str(e)[:300])


def cmd_daemon(cfg, db):
    import schedule
    for t in cfg["daemon"]["run_times"]:
        schedule.every().day.at(t).do(cmd_run, cfg, db)
    day, t = cfg["daemon"]["weekly_review"].split()
    getattr(schedule.every(), day.lower()).at(t).do(cmd_weekly, cfg, db)
    print("daemon running (Ctrl+C to stop). Jobs:", schedule.get_jobs())
    while True:
        schedule.run_pending()
        time.sleep(30)


def cmd_clip(cfg, db, url, n=3, do_upload=False):
    from ytagent import clipper, uploader
    clips = clipper.make_clips(url, n, cfg)
    if do_upload:
        yt = uploader.get_service()
        for meta in clips:
            uploader.upload(yt, meta, cfg, uploader.next_slot(db, cfg) if cfg["upload"]["schedule"] else None)
    return clips


def cmd_doctor(cfg):
    from ytagent import selfcheck
    return selfcheck.run(cfg, validate_cfg)


def main():
    ap = argparse.ArgumentParser(description="Autonomous YouTube channel agent")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("doctor")
    sub.add_parser("auth")
    a = sub.add_parser("add"); a.add_argument("topic", nargs="?"); a.add_argument("--file")
    sub.add_parser("queue")
    m = sub.add_parser("make"); m.add_argument("topic")
    r = sub.add_parser("run"); r.add_argument("-n", type=int)
    sub.add_parser("plan")
    sub.add_parser("stats")
    sub.add_parser("engage")
    sub.add_parser("daemon")
    c = sub.add_parser("clip"); c.add_argument("url"); c.add_argument("-n", type=int, default=3)
    c.add_argument("--upload", action="store_true")
    args = ap.parse_args()

    cfg, db = normalize(load_cfg()), DB()
    if args.cmd == "doctor":
        sys.exit(0 if cmd_doctor(cfg) else 1)
    elif args.cmd == "auth":
        from ytagent import uploader
        uploader.get_service(); print("logged in; token.json saved")
    elif args.cmd == "add":
        topics = [t.strip() for t in open(args.file, encoding="utf-8")] if args.file else [args.topic]
        for t in filter(None, topics):
            print("added" if db.add_topic(t) else "duplicate", "-", t)
    elif args.cmd == "queue":
        for r_ in db.all_topics():
            print(f"{r_['id']:>4} {r_['status']:<9} {r_['topic'][:60]}  {r_['video_id'] or ''}  {r_['error'] or ''}")
    elif args.cmd == "make":
        from ytagent import pipeline
        tid = db.add_topic(args.topic) or 0
        pipeline.make_video(args.topic, cfg, tid)
    elif args.cmd == "run":
        cmd_run(cfg, db, args.n)
    elif args.cmd == "plan":
        from ytagent import growth
        print(growth.plan_topics(db, cfg))
    elif args.cmd == "stats":
        from ytagent import growth, uploader
        for r_ in growth.refresh_stats(uploader.get_service(), db):
            print(f"{r_['views']:>8} views {r_['likes']:>6} likes  {r_['title']}")
    elif args.cmd == "engage":
        from ytagent import growth, uploader
        growth.engage(uploader.get_service(), db, cfg)
    elif args.cmd == "daemon":
        cmd_daemon(cfg, db)
    elif args.cmd == "clip":
        cmd_clip(cfg, db, args.url, args.n, args.upload)


if __name__ == "__main__":
    main()
