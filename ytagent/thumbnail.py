from PIL import Image, ImageDraw, ImageEnhance, ImageFont

from . import render


def _font(size):
    for name in ("arialbd.ttf", "Arial Bold.ttf", "DejaVuSans-Bold.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def make(video, text, dst, cwd, at=2.0):
    frame = "thumb_frame.jpg"
    render.run(["ffmpeg", "-y", "-ss", str(at), "-i", video, "-frames:v", "1", "-q:v", "2", frame], cwd)
    img = Image.open(f"{cwd}/{frame}").convert("RGB").resize((1280, 720))
    img = ImageEnhance.Brightness(img).enhance(0.6)
    d = ImageDraw.Draw(img)
    f = _font(150)
    lines, line = [], ""
    for w in (text or "").upper().split():
        t = (line + " " + w).strip()
        if d.textlength(t, font=f) > 1100 and line:
            lines.append(line)
            line = w
        else:
            line = t
    lines.append(line)
    y = 360 - len(lines) * 90
    for ln in lines:
        x = (1280 - d.textlength(ln, font=f)) / 2
        d.text((x, y), ln, font=f, fill="#FFE500", stroke_width=10, stroke_fill="black")
        y += 170
    img.save(f"{cwd}/{dst}", quality=92)
