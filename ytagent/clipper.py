import json
from pathlib import Path

from . import captions, llm, render


def download(url, folder):
    import yt_dlp
    opts = {"format": "bv*[height<=1080]+ba/b[height<=1080]", "merge_output_format": "mp4",
            "outtmpl": str(Path(folder) / "%(id)s.%(ext)s"), "quiet": True}
    with yt_dlp.YoutubeDL(opts) as y:
        info = y.extract_info(url, download=True)
        return Path(y.prepare_filename(info)).with_suffix(".mp4"), info.get("title", "video")


def pick_highlights(words, n, cfg):
    lines, buf, t0 = [], [], None
    for w in words:  # ~10 second transcript lines with timestamps
        t0 = w["start"] if t0 is None else t0
        buf.append(w["w"])
        if w["end"] - t0 > 10:
            lines.append(f"[{t0:.0f}s] {' '.join(buf)}")
            buf, t0 = [], None
    if buf:
        lines.append(f"[{t0:.0f}s] {' '.join(buf)}")
    prompt = f"""Below is a timestamped transcript. Pick the {n} best moments for viral vertical clips.
Each clip: 20-55 seconds, starts on a strong hook, is a complete thought, ends cleanly.
Return JSON: {{"clips": [{{"start": seconds, "end": seconds, "title": "...", "reason": "..."}}]}}

{chr(10).join(lines)}"""
    return llm.ask(prompt, cfg, json_mode=True).get("clips", [])[:n]


def make_clips(url, n, cfg):
    out = Path(cfg["paths"]["output"]).resolve() / "clips"
    out.mkdir(parents=True, exist_ok=True)
    src, title = download(url, out)
    print("transcribing (local whisper)...")
    words = captions.transcribe_words(src, cfg)
    total = render.duration(src.name, out)
    results = []
    for i, c in enumerate(pick_highlights(words, n, cfg)):
        s, e = float(c["start"]), min(float(c["end"]), total)
        if e - s < 8:
            continue
        ass, dst = f"c{i}.ass", f"{src.stem}_clip{i}.mp4"
        captions.build_ass(words, out / ass, 1080, 1920, cfg, offset=s, t_end=e)
        fc = ("[0:v]split[a][b];[a]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=25:5[bg];"
              f"[b]scale=1080:-2[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2,ass={ass}[v]")
        render.run(["ffmpeg", "-y", "-ss", f"{s:.2f}", "-t", f"{e - s:.2f}", "-i", src.name,
                    "-filter_complex", fc, "-map", "[v]", "-map", "0:a",
                    "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-c:a", "aac", dst], out)
        meta = {"title": str(c.get("title", title))[:95],
                "description": f"{c.get('reason', '')}\n#Shorts", "tags": [],
                "video": str(out / dst), "thumb": None}
        results.append(meta)
        print(f"  clip {i}: {meta['title']}  ({s:.0f}s-{e:.0f}s)")
    (out / f"{src.stem}_clips.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    return results
