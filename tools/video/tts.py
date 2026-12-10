"""Make one voice clip per narration line and record each clip's length.

Usage: python tools/video/tts.py SITE OUT_DIR [--fake]
A line may be one sentence or a list of sentences; each sentence gets its
own clip, OUT_DIR/voice/<step>-<n>.mp3, and OUT_DIR/durations.json lists
the clip lengths per step.
--fake writes silent clips sized to the text, for offline tests.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent


def duration(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", str(path)],
        check=True, capture_output=True, text=True).stdout
    return float(out.strip())


async def speak(text: str, voice: str, rate: str, path: Path) -> None:
    import edge_tts
    await edge_tts.Communicate(text, voice, rate=rate).save(str(path))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("site")
    ap.add_argument("out")
    ap.add_argument("--fake", action="store_true")
    a = ap.parse_args()
    cfg = json.loads((HERE / "narration.json").read_text(encoding="utf-8"))
    site = cfg["sites"][a.site]
    voice_dir = Path(a.out) / "voice"
    voice_dir.mkdir(parents=True, exist_ok=True)
    lengths = {}
    for step, value in site["lines"].items():
        sentences = [value] if isinstance(value, str) else value
        lengths[step] = []
        for n, text in enumerate(sentences):
            path = voice_dir / f"{step}-{n}.mp3"
            if a.fake:
                secs = max(1.5, len(text) * 0.22)
                subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                                f"sine=frequency=440:duration={secs}", str(path)],
                               check=True)
            else:
                for attempt in range(4):  # the speech service drops calls now and then
                    try:
                        asyncio.run(speak(text, cfg["voice"], cfg["rate"], path))
                        break
                    except Exception as exc:
                        if attempt == 3:
                            raise
                        print(f"{step}-{n}: retry after {exc!r}")
                        time.sleep(3 * (attempt + 1))
            lengths[step].append(round(duration(path), 3))
            print(f"{step}-{n}: {lengths[step][-1]}s")
    (Path(a.out) / "durations.json").write_text(json.dumps(lengths, indent=2))


if __name__ == "__main__":
    main()
