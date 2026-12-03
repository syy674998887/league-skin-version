"""Record a real-browser walkthrough of a skin archive site.

Usage: python tools/video/record.py URL OUT_DIR [--width 1920 --height 1080]
Writes OUT_DIR/raw.webm. Each step is best-effort so one missing
control does not stop the recording.
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright


def step(name, fn):
    try:
        fn()
        print(f"ok   {name}")
    except Exception as exc:  # keep recording
        print(f"skip {name}: {exc}", file=sys.stderr)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("url")
    ap.add_argument("out")
    ap.add_argument("--width", type=int, default=1920)
    ap.add_argument("--height", type=int, default=1080)
    ap.add_argument("--query", default="Ahri")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    size = {"width": a.width, "height": a.height}

    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport=size, record_video_dir=str(out),
                                  record_video_size=size, locale="zh-CN",
                                  color_scheme="dark")
        page = ctx.new_page()
        page.goto(a.url, wait_until="networkidle")
        page.wait_for_function("document.querySelectorAll('#skin-grid .skin-card').length > 0", timeout=90000)
        page.wait_for_timeout(2500)

        def scroll():
            for _ in range(6):
                page.mouse.wheel(0, 450)
                page.wait_for_timeout(500)
            page.wait_for_timeout(800)

        def version_jump():
            links = page.locator("#version-strip a")
            n = links.count()
            links.nth(min(20, n - 1)).click()
            page.wait_for_timeout(2500)
            links.nth(0).click()
            page.wait_for_timeout(2000)

        def search():
            box = page.locator("#skin-search")
            box.click()
            box.type(a.query, delay=180)
            page.wait_for_timeout(2500)

        def detail():
            page.locator("#skin-grid .skin-card:visible").first.click()
            page.wait_for_selector("#art-viewer", state="visible", timeout=10000)
            page.wait_for_timeout(3000)
            modes = page.locator("#art-viewer-modes button")
            for i in range(modes.count()):
                modes.nth(i).click()
                page.wait_for_timeout(1500)
            page.locator("#art-viewer-close").click()
            page.wait_for_timeout(1200)

        def reset():
            page.locator("#clear-filters").click()
            page.wait_for_timeout(1500)

        def theme():
            page.locator("#theme-toggle").click()
            page.wait_for_timeout(2000)
            page.locator("#language-toggle").click()
            page.wait_for_timeout(2000)

        for name, fn in [("scroll", scroll), ("version jump", version_jump),
                         ("search", search), ("detail", detail),
                         ("reset", reset), ("theme+language", theme)]:
            step(name, fn)

        video = page.video
        ctx.close()
        browser.close()
        shutil.move(video.path(), out / "raw.webm")


if __name__ == "__main__":
    main()
