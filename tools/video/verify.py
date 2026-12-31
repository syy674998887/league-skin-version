"""Check that a finished MP4 really has the voice where the subtitles are.

Usage: python tools/video/verify.py OUT_DIR/SITE.mp4 OUT_DIR/SITE.srt
Prints the audio stream and, for every subtitle, the loudness of the audio
under it. Exits non-zero if there is no audio stream or any subtitle sits
over near-silence.
"""
from __future__ import annotations

import re
import subprocess
import sys

QUIET_DB = -45.0  # a voice line is far louder than this


def seconds(stamp: str) -> float:
    h, m, rest = stamp.split(":")
    s, ms = rest.split(",")
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000


def mean_volume(path: str, start: float, length: float) -> float:
    err = subprocess.run(
        ["ffmpeg", "-hide_banner", "-ss", f"{start:.3f}", "-t", f"{length:.3f}",
         "-i", path, "-vn", "-af", "volumedetect", "-f", "null", "-"],
        capture_output=True, text=True).stderr
    found = re.search(r"mean_volume: (-?[\d.]+|-inf) dB", err)
    return float(found.group(1)) if found and found.group(1) != "-inf" else -99.0


def main() -> None:
    mp4, srt = sys.argv[1], sys.argv[2]
    streams = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries",
         "stream=codec_name,sample_rate,channels,duration", "-of", "compact", mp4],
        capture_output=True, text=True).stdout.strip()
    if not streams:
        sys.exit(f"{mp4}: no audio stream")
    print("audio:", streams)
    blocks = open(srt, encoding="utf-8").read().strip().split("\n\n")
    bad = 0
    for block in blocks:
        lines = block.splitlines()
        start, end = (seconds(x.strip()) for x in lines[1].split("-->"))
        db = mean_volume(mp4, start, end - start)
        ok = db > QUIET_DB
        bad += not ok
        print(f"{'ok ' if ok else 'BAD'} {start:6.2f}-{end:6.2f} {db:6.1f} dB  {lines[2]}")
    gap_db = mean_volume(mp4, 0, 0.3)
    print(f"first 0.3 s before any line: {gap_db:.1f} dB")
    if bad:
        sys.exit(f"{bad} subtitle(s) over near-silence")


if __name__ == "__main__":
    main()
