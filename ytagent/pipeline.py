import json
import random
from pathlib import Path

from . import captions, footage, render, script, thumbnail, voice


def make_video(topic, cfg, tid):
    fmt = cfg["video"]["format"]
    W, H = (1080, 1920) if fmt == "short" else (1920, 1080)
    work = Path(cfg["paths"]["output"]) / f"{tid:04d}"
    work.mkdir(parents=True, exist_ok=True)
    work = work.resolve()

    print(f"[{tid}] writing script: {topic}")
    sc = script.generate(topic, cfg)
    (work / "script.json").write_text(json.dumps(sc, indent=2, ensure_ascii=False), encoding="utf-8")

    used, vids, wavs, words, cursor = set(), [], [], [], 0.0
    for i, s in enumerate(sc["scenes"]):
        print(f"[{tid}] scene {i + 1}/{len(sc['scenes'])}")
        mp3, wav, bg, clip = f"s{i:02d}.mp3", f"s{i:02d}.wav", f"b{i:02d}.mp4", f"v{i:02d}.mp4"
        voice.synth(s["narration"], work / mp3, cfg)
        render.to_wav(mp3, wav, work)
        dur = render.duration(wav, work)
        src = footage.fetch(s.get("visual", ""), work / bg, fmt, cfg, used)
        render.scene(bg if src else None, dur, W, H, clip, work)
        words += captions.estimate_words(s["narration"], cursor, max(0.1, dur - 0.2))
        cursor += dur
        vids.append(clip)
        wavs.append(wav)

    print(f"[{tid}] assembling")
    render.concat(vids, "video_all.mp4", work)
    render.concat(wavs, "voice_all.wav", work)  # wav -> demuxer concat is safe (same params)

    if cfg["captions"].get("timing", "estimate") == "whisper":
        words = captions.transcribe_words(work / "voice_all.wav", cfg)
    captions.build_ass(words, work / "captions.ass", W, H, cfg)

    music_dir = Path(cfg["paths"]["music"])
    tracks = list(music_dir.glob("*.mp3")) if music_dir.exists() else []
    music = None
    if tracks:
        pick = random.choice(tracks)
        (work / "music.mp3").write_bytes(pick.read_bytes())
        music = "music.mp3"

    render.final("video_all.mp4", "voice_all.wav", "captions.ass", music, "final.mp4", work)

    thumb = None
    if fmt == "long":
        thumbnail.make("final.mp4", sc.get("thumbnail_text") or sc["title"], "thumb.jpg", work)
        thumb = str(work / "thumb.jpg")

    desc = sc["description"].strip()
    if fmt == "short" and "#shorts" not in desc.lower():
        desc += "\n#Shorts"
    if used:
        desc += "\n\nStock footage: Pexels, Pixabay"
    meta = {"title": sc["title"], "description": desc, "tags": sc["tags"],
            "video": str(work / "final.mp4"), "thumb": thumb}
    (work / "meta.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[{tid}] done -> {meta['video']}")
    return meta
