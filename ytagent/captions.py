_model = None


def transcribe_words(audio, cfg):
    """Word-level timestamps using faster-whisper (free, runs locally on CPU)."""
    global _model
    from faster_whisper import WhisperModel

    if _model is None:
        _model = WhisperModel(cfg["captions"]["whisper_model"], device="cpu", compute_type="int8")
    segs, _ = _model.transcribe(str(audio), word_timestamps=True)
    words = []
    for s in segs:
        for w in s.words or []:
            words.append({"w": w.word.strip(), "start": w.start, "end": w.end})
    return words


def _t(s):
    cs = max(0, int(round(s * 100)))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    sec, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{sec:02d}.{cs:02d}"


def build_ass(words, path, W, H, cfg, offset=0.0, t_end=None):
    """Write a word-highlight ASS subtitle file. Times are shifted by -offset."""
    c = cfg["captions"]
    vertical = H > W
    size = c["font_size"] if vertical else int(c["font_size"] * 0.6)
    margin_v = int(H * 0.28) if vertical else 70
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{c['font']},{size},&H00FFFFFF,&H000000FF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,6,2,2,60,60,{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    ws = [w for w in words if w["start"] >= offset and (t_end is None or w["end"] <= t_end)]
    n = int(c["words_per_line"])
    lines = []
    for i in range(0, len(ws), n):
        chunk = ws[i:i + n]
        for j, w in enumerate(chunk):
            start = w["start"] - offset
            end = (chunk[j + 1]["start"] if j + 1 < len(chunk) else w["end"] + 0.05) - offset
            parts = []
            for k, x in enumerate(chunk):
                txt = x["w"].upper().replace("{", "").replace("}", "")
                parts.append(r"{\c&H00FFFF&}" + txt + r"{\c&HFFFFFF&}" if k == j else txt)
            lines.append(f"Dialogue: 0,{_t(start)},{_t(end)},Default,,0,0,0,,{' '.join(parts)}")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(head + "\n".join(lines) + "\n")


def estimate_words(text, t0, dur):
    """Spread words across [t0, t0+dur] by length. Accurate enough inside one short scene,
    and removes the need for a speech-recognition model when making videos."""
    toks = text.split()
    if not toks:
        return []
    wts = [len(t) + 1 + (4 if t[-1] in ".,!?;:" else 0) for t in toks]
    tot, t, out = sum(wts), t0, []
    for tok, wt in zip(toks, wts):
        d = dur * wt / tot
        out.append({"w": tok, "start": t, "end": t + d})
        t += d
    return out
