import datetime as dt
import os
import time
from zoneinfo import ZoneInfo

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube",
    "https://www.googleapis.com/auth/youtube.force-ssl",
]


def get_service():
    creds = None
    if os.path.exists("token.json"):
        creds = Credentials.from_authorized_user_file("token.json", SCOPES)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file("client_secret.json", SCOPES)
            creds = flow.run_local_server(port=0)
        with open("token.json", "w", encoding="utf-8") as fh:
            fh.write(creds.to_json())
    return build("youtube", "v3", credentials=creds)


def next_slot(db, cfg):
    """Next free publish slot (tz-aware datetime) after now and after the last scheduled video."""
    tz = ZoneInfo(cfg["upload"]["timezone"])
    times = sorted(cfg["upload"]["publish_times"])
    start = dt.datetime.now(tz) + dt.timedelta(minutes=20)
    last = db.last_scheduled()
    if last:
        start = max(start, dt.datetime.fromisoformat(last))
    day = start.date()
    for _ in range(800):
        for t in times:
            h, m = map(int, t.split(":"))
            cand = dt.datetime(day.year, day.month, day.day, h, m, tzinfo=tz)
            if cand > start:
                return cand
        day += dt.timedelta(days=1)


def upload(yt, meta, cfg, slot=None):
    status = {"privacyStatus": cfg["upload"]["privacy"], "selfDeclaredMadeForKids": False}
    if cfg["upload"].get("disclose_ai"):
        status["containsSyntheticMedia"] = True
    if slot:
        status["privacyStatus"] = "private"
        status["publishAt"] = slot.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    body = {
        "snippet": {
            "title": meta["title"][:100],
            "description": meta["description"][:4900],
            "tags": meta["tags"][:15],
            "categoryId": str(cfg["upload"]["category_id"]),
        },
        "status": status,
    }
    media = MediaFileUpload(meta["video"], chunksize=8 * 1024 * 1024, resumable=True, mimetype="video/mp4")
    req = yt.videos().insert(part="snippet,status", body=body, media_body=media)
    resp, tries = None, 0
    while resp is None:
        try:
            _, resp = req.next_chunk()
        except HttpError as e:
            if e.resp.status in (500, 502, 503, 504) and tries < 5:
                tries += 1
                time.sleep(2 ** tries)
            else:
                raise
    vid = resp["id"]
    if meta.get("thumb"):
        try:
            yt.thumbnails().set(videoId=vid, media_body=MediaFileUpload(meta["thumb"])).execute()
        except Exception as e:  # needs a phone-verified channel; not fatal
            print(f"  thumbnail not set: {e}")
    print(f"  uploaded: https://youtu.be/{vid}" + (f" (publishes {status['publishAt']})" if slot else ""))
    return vid
