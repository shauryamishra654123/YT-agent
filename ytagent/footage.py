import os

import requests


def _download(url, out):
    with requests.get(url, stream=True, timeout=120) as dl:
        dl.raise_for_status()
        with open(out, "wb") as fh:
            for chunk in dl.iter_content(1 << 20):
                fh.write(chunk)


def _pexels(query, out, fmt, used):
    key = os.environ.get("PEXELS_API_KEY")
    if not key:
        return None
    portrait = fmt == "short"
    r = requests.get(
        "https://api.pexels.com/videos/search",
        headers={"Authorization": key},
        params={"query": query, "orientation": "portrait" if portrait else "landscape", "per_page": 15},
        timeout=30,
    )
    r.raise_for_status()
    target_w = 1080 if portrait else 1920
    for v in r.json().get("videos", []):
        if ("px", v["id"]) in used:
            continue
        files = [f for f in v["video_files"] if f.get("file_type") == "video/mp4" and f.get("width")]
        if not files:
            continue
        best = min(files, key=lambda f: abs(f["width"] - target_w))
        _download(best["link"], out)
        used.add(("px", v["id"]))
        return out
    return None


def _pixabay(query, out, fmt, used):
    key = os.environ.get("PIXABAY_API_KEY")
    if not key:
        return None
    portrait = fmt == "short"
    r = requests.get(
        "https://pixabay.com/api/videos/",
        params={"key": key, "q": query[:100], "per_page": 20, "safesearch": "true"},
        timeout=30,
    )
    r.raise_for_status()
    hits = r.json().get("hits", [])

    def pick(h):
        for k in ("large", "medium", "small"):
            v = (h.get("videos") or {}).get(k) or {}
            if v.get("url"):
                return v
        return None

    def right_shape(h):
        v = pick(h)
        return bool(v) and (v.get("height", 0) > v.get("width", 0)) == portrait

    hits.sort(key=lambda h: not right_shape(h))  # matching orientation first
    for h in hits:
        if ("pb", h["id"]) in used or not pick(h):
            continue
        _download(pick(h)["url"], out)
        used.add(("pb", h["id"]))
        return out
    return None


def fetch(query, out, fmt, cfg, used):
    """Download a free stock clip for `query` to `out` (Pexels, then Pixabay). Returns path or None."""
    for source in (_pexels, _pixabay):
        try:
            got = source(query, out, fmt, used)
            if got:
                return got
        except Exception as e:
            print(f"  {source.__name__[1:]} lookup failed for '{query}': {e}")
    return None
