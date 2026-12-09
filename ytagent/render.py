import random
import subprocess
from pathlib import Path


def run(cmd, cwd):
    p = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {' '.join(cmd[:6])}...\n{p.stderr[-1500:]}")
    return p


def duration(path, cwd):
    p = run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=nw=1:nk=1", str(path)], cwd)
    return float(p.stdout.strip())


def to_wav(src, dst, cwd, pad=0.2):
    run(["ffmpeg", "-y", "-i", src, "-ar", "44100", "-ac", "2",
         "-af", f"apad=pad_dur={pad}", dst], cwd)


def scene(src, dur, W, H, dst, cwd):
    if src:
        cmd = ["ffmpeg", "-y", "-stream_loop", "-1", "-i", src, "-t", f"{dur:.3f}",
               "-vf", f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps=30,setsar=1,format=yuv420p",
               "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", dst]
    else:  # no footage available -> solid colour so the pipeline never stops
        colour = random.choice(["0x14213d", "0x1b4332", "0x3c096c", "0x6a040f"])
        cmd = ["ffmpeg", "-y", "-f", "lavfi", "-i", f"color=c={colour}:s={W}x{H}:r=30:d={dur:.3f}",
               "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-pix_fmt", "yuv420p", dst]
    run(cmd, cwd)


def concat(files, dst, cwd, reencode_audio=False):
    lst = Path(cwd) / "concat.txt"
    lst.write_text("".join(f"file '{f}'\n" for f in files), encoding="utf-8")
    run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", "concat.txt", "-c", "copy", dst], cwd)


def final(video, voice, ass, music, dst, cwd):
    cmd = ["ffmpeg", "-y", "-i", video, "-i", voice]
    vf = f"[0:v]ass={ass}[v]"
    if music:
        cmd += ["-stream_loop", "-1", "-i", music]
        fc = vf + ";[2:a]volume=0.08[m];[1:a][m]amix=inputs=2:duration=first:dropout_transition=0[a]"
        amap = "[a]"
    else:
        fc, amap = vf, "1:a"
    cmd += ["-filter_complex", fc, "-map", "[v]", "-map", amap,
            "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", dst]
    run(cmd, cwd)
