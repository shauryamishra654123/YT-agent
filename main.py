import argparse
import os
import shutil
import sys
import time

import yaml
from dotenv import load_dotenv

from ytagent.db import DB

load_dotenv()


def load_cfg():
    with open("config.yaml", encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def process(db, cfg, row, yt):
    tid = row["id"]
    meta = None
    if row["status"] == "queued":
        from ytagent import pipeline
        db.update(tid, status="making", error=None)
        try:
            meta = pipeline.make_video(row["topic"], cfg, tid)
            db.update(tid, status="made", title=meta["title"], path=meta["video"])
        except Exception as e:
            db.update(tid, status="failed", error=str(e)[:500])
            print(f"[{tid}] FAILED while making: {e}")
            return
    else:  # 'made' earlier but upload failed -> retry upload only
        import json
        from pathlib import Path
        meta = json.loads((Path(cfg["paths"]["output"]) / f"{tid:04d}" / "meta.json").read_text(encoding="utf-8"))
    try:
        from ytagent import uploader
        print(f"[{tid}] uploading...")
        slot = uploader.next_slot(db, cfg) if cfg["upload"]["schedule"] else None
        vid = uploader.upload(yt(), meta, cfg, slot)
        db.update(tid, status="uploaded", video_id=vid, scheduled_at=slot.isoformat() if slot else None, error=None)
    except Exception as e:
        db.update(tid, error=f"upload: {str(e)[:450]}")
        print(f"[{tid}] upload failed (video kept, will retry next run): {e}")


def cmd_run(cfg, db, limit=None):
    from ytagent import growth, uploader
    svc = {}
    yt = lambda: svc.setdefault("yt", uploader.get_service())
    if db.queued_count() < cfg["limits"]["min_queue"]:
        try:
            print("queue low -> planning topics:", growth.plan_topics(db, cfg))
        except Exception as e:
            print("planning failed:", e)
    for _ in range(limit or cfg["limits"]["videos_per_run"]):
        row = db.next_pending()
        if not row:
            print("queue empty - add topics with: python main.py add \"topic\"")
            break
        process(db, cfg, row, yt)


def cmd_weekly(cfg, db):
    from ytagent import growth, uploader
    yt = uploader.get_service()
    perf = growth.refresh_stats(yt, db)
    print("\nTop videos:")
    for r in perf[:5]:
        print(f"  {r['views']:>8} views  {r['title']}")
    print("new topics:", growth.plan_topics(db, cfg))
    growth.engage(yt, db, cfg)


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
    ok = True
    for tool in ("ffmpeg", "ffprobe"):
        found = shutil.which(tool)
        print(f"{tool}: {'OK' if found else 'MISSING'}")
        ok &= bool(found)
    for key in ("GEMINI_API_KEY", "PIXABAY_API_KEY", "PEXELS_API_KEY"):
        print(f"{key}: {'set' if os.environ.get(key) else 'missing'}")
    print("client_secret.json:", "OK" if os.path.exists("client_secret.json") else "missing")
    print("token.json (logged in):", "yes" if os.path.exists("token.json") else "no - run: python main.py auth")
    if cfg["channel"]["niche"].startswith("DESCRIBE"):
        print("config.yaml: set channel.niche first!")
    return ok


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

    cfg, db = load_cfg(), DB()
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
    elif args.cmd == "make":  # make a video locally, no upload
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
