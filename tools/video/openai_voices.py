"""Say the whole narration of both sites in several OpenAI voices.

Usage: python tools/video/openai_voices.py OUT_DIR voice [voice ...]
Needs OPENAI_API_KEY in the environment; the key is never printed or saved.
Each distinct sentence becomes voices/openai-<voice>/<id>.mp3 (the id comes
from the text), which tts.py reuses, so a later re-record needs no key. Also
writes one listening file per site and voice, OUT_DIR/<site>-<voice>.mp3,
and prints every file as base64 between markers, so it can be taken from
the log. The first sentence picks the model: the newest one the account may
use, from MODELS.
"""
from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tts  # noqa: E402

MODELS = ["gpt-4o-mini-tts", "tts-1-hd", "tts-1"]
STYLE = ("用自然、轻松的普通话说，像 B 站 UP 主在给朋友介绍自己做的网站："
         "语气亲切，有起伏，语速稍快，不要播音腔。")


class Refused(Exception):
    pass


def request(text: str, voice: str, model: str, out: Path) -> None:
    body = {"model": model, "voice": voice, "input": text, "response_format": "mp3"}
    if model == "gpt-4o-mini-tts":
        body["instructions"] = STYLE
    req = urllib.request.Request(
        "https://api.openai.com/v1/audio/speech", data=json.dumps(body).encode(),
        headers={"Authorization": "Bearer " + os.environ["OPENAI_API_KEY"],
                 "Content-Type": "application/json"})
    for attempt in range(8):
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                out.write_bytes(r.read())
            return
        except urllib.error.HTTPError as exc:
            try:  # the type and code only: the message can quote part of the key
                err = json.loads(exc.read()).get("error", {})
                why = f"{exc.code} {err.get('type')} {err.get('code')}"
            except Exception:
                why = str(exc.code)
            if exc.code == 429 and "quota" not in why:
                wait = 25 * (attempt + 1)
                print(f"  rate limited ({why}), waiting {wait}s")
                time.sleep(wait)
                continue
            if exc.code >= 500:
                time.sleep(10)
                continue
            raise Refused(why) from None
    raise Refused("still rate limited")


def main() -> None:
    if not os.environ.get("OPENAI_API_KEY"):
        sys.exit("OPENAI_API_KEY is not set: add it as a repository secret")
    out, voices = Path(sys.argv[1]), sys.argv[2:]
    out.mkdir(parents=True, exist_ok=True)
    cfg = json.loads((tts.HERE / "narration.json").read_text(encoding="utf-8"))
    sites = {name: [s for v in site["lines"].values()
                    for s in ([v] if isinstance(v, str) else v)]
             for name, site in cfg["sites"].items()}
    gap = out / "gap.mp3"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                    "anullsrc=r=24000:cl=mono", "-t", "0.35", str(gap)], check=True)
    model, made = None, []
    for voice in voices:
        folder = tts.HERE / "voices" / f"openai-{voice}"
        folder.mkdir(parents=True, exist_ok=True)
        for site, sentences in sites.items():
            parts = []
            for text in sentences:
                clip = folder / f"{tts.clip_id(text)}.mp3"
                if not clip.exists():
                    for m in ([model] if model else MODELS):
                        try:
                            request(text, voice, m, clip)
                            if model != m:
                                print(f"model: {m}")
                            model = m
                            break
                        except Refused as why:
                            print(f"  {m} refused: {why}")
                    else:
                        sys.exit("no model would take the request")
                    made.append(clip)
                    print(f"{voice} {tts.duration(clip):4.1f}s {text}")
                parts += [clip, gap]
            listen = out / f"{site}-{voice}.mp3"
            lst = out / "list.txt"
            lst.write_text("".join(f"file '{p.resolve()}'\n" for p in parts[:-1]))
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0",
                            "-i", str(lst), "-ac", "1", "-b:a", "96k", str(listen)],
                           check=True)
            made.append(listen)
            print(f"{listen.name}: {tts.duration(listen):.1f}s")
    (out / "model.txt").write_text(model or "")
    for path in made:
        name = path.relative_to(tts.HERE) if path.is_relative_to(tts.HERE) else path.name
        print(f"clip-begin {name}")
        print(base64.b64encode(path.read_bytes()).decode())
        print("clip-end")


if __name__ == "__main__":
    main()
