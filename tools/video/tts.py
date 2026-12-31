"""Make one voice clip per narration line and record each clip's length.

Usage: python tools/video/tts.py SITE OUT_DIR [--fake]
A line may be one sentence or a list of sentences; each sentence gets its
own clip, OUT_DIR/voice/<step>-<n>.mp3, and OUT_DIR/durations.json lists
the clip lengths per step.
--fake writes silent clips sized to the text, for offline tests.

narration.json picks the engine: "edge" (Microsoft Edge read-aloud voices
through edge-tts, free, no account) or "chattts" (the open ChatTTS model,
run locally on the CPU, with a fixed speaker taken from chattts_seed) or
"openai" (clips made beforehand by openai_voices.py for "voice").
"""
from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import subprocess
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent


def clip_id(text: str) -> str:
    """A short name for a sentence, so a saved clip is found again by its text."""
    import hashlib
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:12]


def duration(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", str(path)],
        check=True, capture_output=True, text=True).stdout
    return float(out.strip())


async def speak(text: str, voice: str, rate: str, path: Path) -> None:
    import edge_tts
    await edge_tts.Communicate(text, voice, rate=rate).save(str(path))


class ChatVoice:
    """ChatTTS with one fixed speaker, so every sentence sounds like one person."""

    def __init__(self, seed: int, speaker: str | None = None):
        import ChatTTS
        import torch
        self.torch = torch
        self.chat = ChatTTS.Chat()
        if not self.chat.load(source="huggingface", compile=False):
            raise SystemExit("ChatTTS model failed to load")
        # A saved speaker is exact; a seed may give another voice on another
        # torch version, so voices picked by ear are kept as saved speakers.
        if not speaker:
            torch.manual_seed(seed)
            speaker = self.chat.sample_random_speaker()
        self.speaker = speaker
        self.params = ChatTTS.Chat.InferCodeParams(
            spk_emb=speaker,
            temperature=0.3, top_P=0.7, top_K=20)

    def save(self, text: str, path: Path) -> None:
        import wave
        import numpy as np
        self.torch.manual_seed(0)  # same text, same reading
        audio = self.chat.infer([text], skip_refine_text=True,
                                params_infer_code=self.params)[0]
        pcm = (np.clip(np.asarray(audio).reshape(-1), -1, 1) * 32767).astype("<i2")
        wav = path.with_suffix(".wav")
        with wave.open(str(wav), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(24000)
            w.writeframes(pcm.tobytes())
        # Trim the model's leading and trailing silence, then encode.
        trim = ("silenceremove=start_periods=1:start_threshold=-50dB,areverse,"
                "silenceremove=start_periods=1:start_threshold=-50dB,areverse")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(wav), "-af", trim,
                        "-b:a", "128k", str(path)], check=True)
        wav.unlink()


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
    engine = cfg.get("engine", "edge")
    chat = None
    if engine == "chattts" and not a.fake:
        saved = HERE / "voices" / f"chattts-{cfg['chattts_seed']}.txt"
        chat = ChatVoice(cfg["chattts_seed"],
                         saved.read_text().strip() if saved.exists() else None)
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
            elif chat:
                chat.save(text, path)
            elif engine == "openai":
                # Clips made earlier by openai_voices.py, kept in the repo
                # (the OpenAI voices are being retired, so they are not remade).
                saved = HERE / "voices" / f"openai-{cfg['voice']}" / f"{clip_id(text)}.mp3"
                if not saved.exists():
                    raise SystemExit(f"no saved OpenAI clip for: {text}")
                shutil.copy(saved, path)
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
