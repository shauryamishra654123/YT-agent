import os

import requests


def fetch(query, out, fmt, cfg, used):
    """Download a free Pexels clip for `query` to `out`. Returns path or None."""
    key = os.environ.get("PEXELS_API_KEY")
    if not key:
        return None
    portrait = fmt == "short"
    try:
        r = requests.get(
            "https://api.pexels.com/videos/search",
            headers={"Authorization": key},
            params={"query": query, "orientation": "portrait" if portrait else "landscape", "per_page": 15},
            timeout=30,
        )
        r.raise_for_status()
        target_w = 1080 if portrait else 1920
        for v in r.json().get("videos", []):
            if v["id"] in used:
                continue
            files = [f for f in v["video_files"] if f.get("file_type") == "video/mp4" and f.get("width")]
            if not files:
                continue
            best = min(files, key=lambda f: abs(f["width"] - target_w))
            with requests.get(best["link"], stream=True, timeout=120) as dl:
                dl.raise_for_status()
                with open(out, "wb") as fh:
                    for chunk in dl.iter_content(1 << 20):
                        fh.write(chunk)
            used.add(v["id"])
            return out
    except Exception as e:
        print(f"  footage lookup failed for '{query}': {e}")
    return None
