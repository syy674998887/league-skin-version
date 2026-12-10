"""Short voice samples, so a person can pick the voice by ear.

Usage: python tools/video/voice_trial.py OUT_DIR
Reads the first lines of the League narration and says them in several
free voices: Edge read-aloud voices and a few ChatTTS speakers. Prints each
clip's length and median pitch (to tell low and high voices apart), and the
clip itself as base64 between markers, so it can be taken from the log.
"""
from __future__ import annotations

import asyncio
import base64
import json
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tts  # noqa: E402

EDGE = ["zh-CN-YunxiNeural", "zh-CN-XiaoyiNeural"]
SEEDS = [2, 42, 1111, 2222, 3333, 4099, 6666, 8888]


def pitch(path: Path) -> float:
    """Median pitch in Hz of the voiced parts, by autocorrelation."""
    wav = path.with_suffix(".pitch.wav")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(path), "-ac", "1",
                    "-ar", "16000", str(wav)], check=True)
    with wave.open(str(wav)) as w:
        x = np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(float)
    wav.unlink()
    size, hop, found = 640, 160, []
    loud = np.percentile(np.abs(x), 90) * 0.3
    for i in range(0, len(x) - size, hop):
        f = x[i:i + size] - x[i:i + size].mean()
        if np.abs(f).mean() < loud:
            continue
        ac = np.correlate(f, f, "full")[size - 1:]
        lo, hi = 16000 // 400, 16000 // 70
        lag = lo + int(np.argmax(ac[lo:hi]))
        if ac[lag] > 0.4 * ac[0]:
            found.append(16000 / lag)
    return float(np.median(found)) if found else 0.0


def main() -> None:
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    cfg = json.loads((tts.HERE / "narration.json").read_text(encoding="utf-8"))
    text = "".join(cfg["sites"]["league"]["lines"]["intro"])
    clips = []
    for voice in EDGE:
        path = out / f"edge-{voice.split('-')[2].replace('Neural', '').lower()}.mp3"
        asyncio.run(tts.speak(text, voice, "+5%", path))
        clips.append(path)
    chat = tts.ChatVoice(SEEDS[0])
    import ChatTTS
    import torch
    for seed in SEEDS:
        torch.manual_seed(seed)
        chat.params = ChatTTS.Chat.InferCodeParams(
            spk_emb=chat.chat.sample_random_speaker(),
            temperature=0.3, top_P=0.7, top_K=20)
        path = out / f"chattts-{seed}.mp3"
        chat.save(text, path)
        clips.append(path)
    for path in clips:
        print(f"{path.name}: {tts.duration(path):.1f}s, pitch {pitch(path):.0f} Hz")
    for path in clips:
        print(f"clip-begin {path.name}")
        print(base64.b64encode(path.read_bytes()).decode())
        print("clip-end")


if __name__ == "__main__":
    main()
