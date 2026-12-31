"""Record a real-browser walkthrough of a skin archive site.

Usage: python tools/video/record.py SITE OUT_DIR [--url URL]
Reads tools/video/narration.json and OUT_DIR/durations.json (from tts.py)
so each shot lasts at least as long as its voice line. Writes
OUT_DIR/raw.webm and OUT_DIR/timeline.json (seconds from video start).
Each shot is best-effort so one missing control does not stop the take.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent

# A visible pointer: headless recordings show no system cursor.
CURSOR_JS = """
window.addEventListener('DOMContentLoaded', () => {
  const dot = document.createElement('div');
  dot.id = '__rec_cursor';
  Object.assign(dot.style, {
    position: 'fixed', left: '-40px', top: '-40px', width: '22px', height: '22px',
    marginLeft: '-11px', marginTop: '-11px', borderRadius: '50%',
    background: 'rgba(255,255,255,0.85)', border: '2px solid rgba(0,0,0,0.55)',
    boxShadow: '0 0 10px rgba(0,0,0,0.5)', zIndex: 2147483647,
    pointerEvents: 'none', transition: 'transform 120ms ease'
  });
  document.body.appendChild(dot);
  document.addEventListener('mousemove', e => {
    dot.style.left = e.clientX + 'px'; dot.style.top = e.clientY + 'px';
  }, true);
  document.addEventListener('mousedown', () => dot.style.transform = 'scale(0.7)', true);
  document.addEventListener('mouseup', () => dot.style.transform = 'scale(1)', true);
});
"""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("site")
    ap.add_argument("out")
    ap.add_argument("--url", help="override the site URL (for local tests)")
    ap.add_argument("--width", type=int, default=1920)
    ap.add_argument("--height", type=int, default=1080)
    ap.add_argument("--chrome", help="path to a Chrome executable")
    a = ap.parse_args()

    site = json.loads((HERE / "narration.json").read_text(encoding="utf-8"))["sites"][a.site]
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    dur_file = out / "durations.json"
    durations = json.loads(dur_file.read_text()) if dur_file.exists() else {}
    gap = json.loads((HERE / "narration.json").read_text(encoding="utf-8")).get("gap", 0.3)
    size = {"width": a.width, "height": a.height}
    timeline = []

    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=a.chrome) if a.chrome else p.chromium.launch()
        ctx = browser.new_context(viewport=size, record_video_dir=str(out / "tmp"),
                                  record_video_size=size, locale="zh-CN",
                                  color_scheme="dark", device_scale_factor=1)
        ctx.add_init_script(CURSOR_JS)
        page = ctx.new_page()
        t0 = time.monotonic()
        now = lambda: time.monotonic() - t0
        mouse = {"x": size["width"] / 2, "y": size["height"] / 2}

        def move_to(locator, steps=18):
            box = locator.bounding_box()
            x, y = box["x"] + box["width"] / 2, box["y"] + min(box["height"] / 2, 60)
            page.mouse.move(x, y, steps=steps)
            mouse.update(x=x, y=y)
            page.wait_for_timeout(250)

        def click(locator):
            locator.scroll_into_view_if_needed()
            page.wait_for_timeout(500)  # let smooth scrolling settle
            move_to(locator)
            # A real click: waits until the control can take it and lands
            # on the element itself, even if the page moved meanwhile.
            locator.click(timeout=8000)

        current = {"beats": [], "lens": []}

        def lens(name):
            value = durations.get(name, 2.0)
            return value if isinstance(value, list) else [value]

        def beat(k):
            """Start sentence k of the shot's voice here, once sentence k-1 is over.

            The time is kept, so the voice is placed where the action really is,
            even when the page was slower than the sentence before it.
            """
            beats, ls = current["beats"], current["lens"]
            at = beats[k - 1] + ls[k - 1] + gap
            left = at - now()
            if left > 0:
                page.wait_for_timeout(int(left * 1000))
            beats.append(max(at, now()))

        def shot(name, fn):
            start = now()
            current.update(beats=[start + 0.15], lens=lens(name))
            try:
                fn()
                status = "ok"
            except Exception as exc:  # keep recording
                status = f"skip: {exc}".splitlines()[0]
            n = len(current["lens"])
            beats = current["beats"]
            while len(beats) < n:  # an action failed: keep the rest of the voice in order
                beats.append(beats[-1] + current["lens"][len(beats) - 1] + gap)
            left = beats[n - 1] + current["lens"][-1] + 0.45 - now()
            if left > 0:
                page.wait_for_timeout(int(left * 1000))
            end = now()
            timeline.append({"step": name, "start": round(start, 3), "end": round(end, 3),
                             "beats": [round(b, 3) for b in beats[:n]]})
            print(f"{name:8s} {start:6.2f}-{end:6.2f} {status}", file=sys.stderr if status != "ok" else sys.stdout)

        page.goto(a.url or site["url"], wait_until="domcontentloaded")
        page.wait_for_function(
            "document.querySelectorAll('#skin-grid .skin-card').length > 0", timeout=90000)
        page.wait_for_load_state("networkidle", timeout=30000)
        page.mouse.move(mouse["x"], mouse["y"])
        page.wait_for_timeout(600)
        ready = now()

        def intro():
            page.mouse.move(size["width"] * 0.75, 150, steps=25)

        def scroll():
            # Spread seven wheel turns over the first sentence, then the rest.
            pause = max(550, int(current["lens"][0] * 1000 / 8))
            for i in range(7):
                if i == 4 and len(current["lens"]) > 1:
                    beat(1)
                page.mouse.wheel(0, 420)
                page.wait_for_timeout(pause)

        def version():
            links = page.locator("#version-strip a")
            n = links.count()
            click(links.nth(min(12, n - 1)))
            page.wait_for_timeout(2200)
            if len(current["lens"]) > 1:
                beat(1)
            click(links.nth(0))
            page.wait_for_timeout(1500)

        def search():
            box = page.locator("#skin-search")
            click(box)
            if len(current["lens"]) > 1:
                beat(1)  # "for example, search ..." starts as the typing does
            box.press_sequentially(site["query"], delay=260)
            page.wait_for_timeout(1500)

        def detail():
            # Sentence 0: open the skin. 1: image modes. 2: chromas and
            # related skins. 3: the video button (hovered, not opened).
            click(page.locator("#skin-grid .skin-card:visible").first)
            page.wait_for_selector("#art-viewer", state="visible", timeout=10000)
            beat(1)
            modes = page.locator("#art-viewer-modes button:visible")
            for i in range(1, modes.count()):  # the first mode is already shown
                click(modes.nth(i))
                page.wait_for_timeout(1100)
            beat(2)
            chromas = page.locator("#art-viewer-details")
            if chromas.count() and chromas.is_visible():
                move_to(chromas, steps=25)
                page.wait_for_timeout(1200)
            related = page.locator('#art-viewer-actions [data-playlist-type="champion"]')
            if related.count():
                click(related.first)  # opens the list of this champion's skins
                page.wait_for_timeout(1500)
            beat(3)
            video_link = page.locator("#art-viewer-actions a.art-viewer-action")
            if video_link.count():
                move_to(video_link.first, steps=20)  # hover only; it opens YouTube
            beat(4)
            click(page.locator("#art-viewer-close"))
            page.wait_for_timeout(600)

        def reset():
            click(page.locator("#clear-filters"))
            page.wait_for_timeout(1200)

        def theme():
            click(page.locator("#theme-toggle"))
            page.wait_for_timeout(1800)
            click(page.locator("#language-toggle"))
            page.wait_for_timeout(1800)

        def outro():
            click(page.locator("#language-toggle"))
            page.wait_for_timeout(800)
            if len(current["lens"]) > 1:
                beat(1)
            page.evaluate("window.scrollTo({top: 0, behavior: 'smooth'})")
            page.wait_for_timeout(900)
            move_to(page.locator(".github-link"))

        for name, fn in [("intro", intro), ("scroll", scroll), ("version", version),
                         ("search", search), ("detail", detail), ("reset", reset),
                         ("theme", theme), ("outro", outro)]:
            shot(name, fn)
        page.wait_for_timeout(800)

        video = page.video
        ctx.close()
        browser.close()
        shutil.move(video.path(), out / "raw.webm")
        shutil.rmtree(out / "tmp", ignore_errors=True)

    (out / "timeline.json").write_text(json.dumps(
        {"ready": round(ready, 3), "shots": timeline}, indent=2))


if __name__ == "__main__":
    main()
