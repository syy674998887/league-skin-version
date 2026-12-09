"""Add burned-in subtitles and the voice track to a recording.

Usage: python tools/video/mux.py SITE OUT_DIR [--font "Noto Sans CJK SC"]
Reads OUT_DIR/raw.webm, timeline.json, durations.json and voice/*.mp3
(from record.py and tts.py). Writes OUT_DIR/SITE.mp4 (subtitles + voice),
OUT_DIR/SITE.srt and a silent, subtitle-free OUT_DIR/SITE.gif.
"""
from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent


def ts(sec: float) -> str:
    ms = max(0, round(sec * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def run(cmd: list[str]) -> None:
    print("+", " ".join(cmd[:6]), "...")
    subprocess.run(cmd, check=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("site")
    ap.add_argument("out")
    ap.add_argument("--font", default="Noto Sans CJK SC")
    ap.add_argument("--gif-seconds", type=float, default=15)
    a = ap.parse_args()

    out = Path(a.out)
    site = json.loads((HERE / "narration.json").read_text(encoding="utf-8"))["sites"][a.site]
    timeline = json.loads((out / "timeline.json").read_text())
    durations = json.loads((out / "durations.json").read_text())
    offset = max(0.0, timeline["ready"] - 0.3)  # drop the blank page load
    shots = timeline["shots"]
    total = shots[-1]["end"] - offset + 0.8

    srt, inputs, delays = [], [], []
    for i, shot in enumerate(shots, 1):
        step = shot["step"]
        start = shot["start"] - offset + 0.15
        end = min(start + durations[step] + 0.35, shot["end"] - offset)
        srt.append(f"{i}\n{ts(start)} --> {ts(end)}\n{site['lines'][step]}\n")
        inputs += ["-i", str(out / "voice" / f"{step}.mp3")]
        delays.append(round(start * 1000))
    srt_path = out / f"{a.site}.srt"
    srt_path.write_text("\n".join(srt), encoding="utf-8")

    style = (f"FontName={a.font},FontSize=15,PrimaryColour=&H00FFFFFF,"
             "OutlineColour=&H00000000,BackColour=&H80000000,BorderStyle=4,"
             "Outline=1,Shadow=0,MarginV=36")
    n = len(shots)
    audio = "".join(f"[{k + 1}:a]adelay={d}|{d}[v{k}];" for k, d in enumerate(delays))
    audio += "".join(f"[v{k}]" for k in range(n))
    audio += f"amix=inputs={n}:normalize=0:dropout_transition=0,apad[aout]"
    sub = str(srt_path).replace("\\", "/").replace(":", "\\:").replace("'", "\\'")
    video = f"[0:v]subtitles='{sub}':force_style='{style}'[vout]"
    run(["ffmpeg", "-v", "error", "-y", "-ss", f"{offset:.3f}", "-i", str(out / "raw.webm"),
         *inputs, "-filter_complex", f"{video};{audio}",
         "-map", "[vout]", "-map", "[aout]", "-t", f"{total:.3f}",
         "-c:v", "libx264", "-preset", "slow", "-crf", "23", "-pix_fmt", "yuv420p",
         "-r", "25", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart",
         str(out / f"{a.site}.mp4")])

    # README GIF: silent and clean, from the version jump through search.
    gif_from = next(s["start"] for s in shots if s["step"] == "version") - offset
    run(["ffmpeg", "-v", "error", "-y", "-ss", f"{offset + gif_from:.3f}",
         "-t", str(a.gif_seconds), "-i", str(out / "raw.webm"), "-vf",
         "fps=12,scale=960:-1:flags=lanczos,split[a][b];"
         "[a]palettegen=max_colors=128:stats_mode=diff[p];"
         "[b][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle",
         str(out / f"{a.site}.gif")])


if __name__ == "__main__":
    main()
