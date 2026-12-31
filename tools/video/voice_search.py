"""Look through many ChatTTS speakers for clearly female-sounding ones.

ChatTTS has no male or female switch: every seed is a random speaker. This
says one short sentence with each seed and measures two things that set
women's voices apart from men's: the pitch (YIN, median of voiced frames)
and the vocal tract length estimated from the first four formants (women's
is shorter, about 14 to 15 cm against 17 or more). Nobody listens here, so
the result is a shortlist to be judged by ear.

  python voice_search.py scan FIRST COUNT OUT.json   score seeds FIRST..FIRST+COUNT-1
  python voice_search.py pick OUT_DIR SCORES.json... keep the best, say the
      audition lines with them, print each clip and its saved speaker
"""
from __future__ import annotations

import base64
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tts  # noqa: E402

SHORT = "你有没有遇到过这种情况？想知道某个皮肤是哪个版本出的。"
KEEP = 8


def load(path: Path, rate: int) -> np.ndarray:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1",
                          "-ar", str(rate), "-f", "s16le", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, "<i2").astype(float) / 32768


def pitch(x: np.ndarray, sr: int = 16000) -> float:
    """Median YIN pitch in Hz over the louder frames."""
    W, hop, tmin, tmax = 1024, 160, sr // 450, sr // 60
    starts = range(0, len(x) - W - tmax, hop)
    rms = np.array([np.sqrt((x[i:i + W] ** 2).mean()) for i in starts])
    if not len(rms):
        return 0.0
    gate, found = np.percentile(rms, 90) * 0.25, []
    for k, i in enumerate(starts):
        if rms[k] < gate:
            continue
        s, a, n = x[i:i + W + tmax], x[i:i + W], 4096
        c = np.fft.irfft(np.fft.rfft(s, n) * np.conj(np.fft.rfft(a, n)), n)[:tmax]
        e = np.concatenate([[0], np.cumsum(s ** 2)])
        d = e[W] + (e[W:W + tmax] - e[:tmax]) - 2 * c
        cm = np.ones(tmax)
        cm[1:] = d[1:] * np.arange(1, tmax) / np.maximum(np.cumsum(d[1:]), 1e-9)
        t = tmin
        while t < tmax and cm[t] >= 0.2:
            t += 1
        if t >= tmax:
            continue
        while t + 1 < tmax and cm[t + 1] < cm[t]:
            t += 1
        found.append(sr / t)
    return float(np.median(found)) if found else 0.0


def tract(x: np.ndarray, sr: int = 11000) -> float:
    """Vocal tract length in cm from the median of the first four formants."""
    x = np.append(x[0], x[1:] - 0.97 * x[:-1])
    W = 330
    frames = [x[i:i + W] * np.hamming(W) for i in range(0, len(x) - W, 110)]
    energy = np.array([(f ** 2).sum() for f in frames])
    gate, found = np.percentile(energy, 60), []
    for f, en in zip(frames, energy):
        if en < gate:
            continue
        r = np.correlate(f, f, "full")[W - 1:W + 12]
        R = np.array([[r[abs(i - j)] for j in range(12)] for i in range(12)])
        R += np.eye(12) * r[0] * 1e-6
        z = np.roots(np.concatenate([[1], -np.linalg.solve(R, r[1:])]))
        z = z[z.imag > 0]
        fq, bw = np.angle(z) * sr / 2 / np.pi, -np.log(abs(z)) * sr / np.pi
        s = np.sort(fq[(fq > 200) & (fq < 5300) & (bw < 500)])
        if len(s) >= 4:
            found.append(s[:4])
    if not found:
        return 99.0
    m = np.median(np.array(found), 0)
    spacing = np.mean([m[i] / (i + 0.5) for i in range(1, 4)])
    return float(35000 / 2 / spacing)


def speaker(chat, seed: int) -> str:
    import torch
    torch.manual_seed(seed)
    return chat.chat.sample_random_speaker()


def use(chat, spk: str) -> None:
    import ChatTTS
    chat.params = ChatTTS.Chat.InferCodeParams(
        spk_emb=spk, temperature=0.3, top_P=0.7, top_K=20)


def scan(first: int, count: int, out: str) -> None:
    chat, rows, work = tts.ChatVoice(first), [], Path("scan")
    work.mkdir(exist_ok=True)
    for seed in range(first, first + count):
        spk = speaker(chat, seed)
        use(chat, spk)
        path = work / f"{seed}.mp3"
        try:
            chat.save(SHORT, path)
        except Exception as exc:
            print(f"{seed}: failed {exc!r}")
            continue
        row = {"seed": seed, "secs": round(tts.duration(path), 2),
               "pitch": round(pitch(load(path, 16000))),
               "tract": round(tract(load(path, 11000)), 1), "speaker": spk}
        rows.append(row)
        print(f"{seed}: {row['secs']}s pitch {row['pitch']} Hz tract {row['tract']} cm")
    Path(out).write_text(json.dumps(rows))


def pick(out_dir: str, files: list[str]) -> None:
    rows = [r for f in files for r in json.loads(Path(f).read_text())]
    secs = np.median([r["secs"] for r in rows])
    # Drop clips far off the usual length (garbled or cut off), then keep
    # speakers that are high and short-tracted, best combined rank first.
    ok = [r for r in rows if 0.7 * secs < r["secs"] < 1.4 * secs and r["pitch"] > 0]
    by_pitch = sorted(ok, key=lambda r: -r["pitch"])
    by_tract = sorted(ok, key=lambda r: r["tract"])
    rank = {r["seed"]: by_pitch.index(r) + by_tract.index(r) for r in ok}
    best = sorted(ok, key=lambda r: rank[r["seed"]])[:KEEP]
    clear = [r for r in ok if r["pitch"] >= 210 and r["tract"] <= 15.0]
    print(f"{len(rows)} speakers scanned, {len(clear)} both high (210 Hz+) and short-tracted (15 cm or less), keeping {len(best)}")
    cfg = json.loads((tts.HERE / "narration.json").read_text(encoding="utf-8"))
    text = "".join(cfg["sites"]["league"]["lines"]["intro"])
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    chat = tts.ChatVoice(0, best[0]["speaker"] if best else None)
    for r in best:
        use(chat, r["speaker"])
        path = out / f"chattts-{r['seed']}.mp3"
        chat.save(text, path)
        r["full_secs"] = round(tts.duration(path), 1)
        r["full_pitch"] = round(pitch(load(path, 16000)))
        r["full_tract"] = round(tract(load(path, 11000)), 1)
        (out / f"chattts-{r['seed']}.txt").write_text(r["speaker"])
        print(f"keep {r['seed']}: short {r['pitch']} Hz {r['tract']} cm, "
              f"full {r['full_secs']}s {r['full_pitch']} Hz {r['full_tract']} cm")
    for r in best:
        for name in (f"chattts-{r['seed']}.mp3", f"chattts-{r['seed']}.txt"):
            print(f"clip-begin {name}")
            print(base64.b64encode((out / name).read_bytes()).decode())
            print("clip-end")


if __name__ == "__main__":
    if sys.argv[1] == "scan":
        scan(int(sys.argv[2]), int(sys.argv[3]), sys.argv[4])
    else:
        pick(sys.argv[2], sys.argv[3:])
