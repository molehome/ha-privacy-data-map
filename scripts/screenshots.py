"""Capture the panel screenshots shown on privacydatamap.org and in the README.

Run against a throwaway Home Assistant with a demo home, never a real one:
the screenshots show integration names, entity counts and exposures.

    pip install playwright pillow
    python scripts/screenshots.py --url http://localhost:8123 --user demo --password-file .demo_pw

Writes site/src/img/panel-<view>-<light|dark>.webp at 2x. The record view is cut
to its top part (summary tiles and the first rows), which is what the site shows.
Uses the installed Google Chrome (no browser download).
"""

from __future__ import annotations

import argparse
import asyncio
import io
import json
from pathlib import Path
import urllib.parse
import urllib.request

from PIL import Image
from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "site" / "src" / "img"
CHROME = "/usr/bin/google-chrome"


def post(url: str, data: dict, form: bool = False) -> dict:
    body = urllib.parse.urlencode(data).encode() if form else json.dumps(data).encode()
    req = urllib.request.Request(url, data=body, method="POST")
    req.add_header(
        "content-type",
        "application/x-www-form-urlencoded" if form else "application/json",
    )
    with urllib.request.urlopen(req, timeout=30) as res:
        return json.loads(res.read())


def tokens(base: str, user: str, password: str) -> dict:
    client = f"{base}/"
    flow = post(
        f"{base}/auth/login_flow",
        {
            "client_id": client,
            "handler": ["homeassistant", None],
            "redirect_uri": f"{base}/?auth_callback=1",
        },
    )
    step = post(
        f"{base}/auth/login_flow/{flow['flow_id']}",
        {"username": user, "password": password, "client_id": client},
    )
    tok = post(
        f"{base}/auth/token",
        {
            "grant_type": "authorization_code",
            "code": step["result"],
            "client_id": client,
        },
        form=True,
    )
    tok.update({"hassUrl": base, "clientId": client})
    return tok


def save(png: bytes, name: str, max_css_height: int | None = None) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    img = Image.open(io.BytesIO(png)).convert("RGB")
    if max_css_height and img.height > max_css_height * 2:
        img = img.crop((0, 0, img.width, max_css_height * 2))
    img.save(OUT / f"{name}.webp", "WEBP", quality=86, method=6)
    print(f"{name}: {img.width // 2}x{img.height // 2} CSS px")


async def capture(base: str, tok: dict) -> None:
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            executable_path=CHROME, args=["--no-sandbox"]
        )
        for theme in ("light", "dark"):
            ctx = await browser.new_context(
                viewport={"width": 1240, "height": 1000},
                device_scale_factor=2,
                color_scheme=theme,
                locale="en-GB",
            )
            await ctx.add_init_script(
                f"""
                localStorage.setItem("hassTokens", {json.dumps(json.dumps(tok))});
                localStorage.setItem("dockedSidebar", '"always_hidden"');
                localStorage.setItem("selectedTheme", {json.dumps(json.dumps({"theme": "default", "dark": theme == "dark"}))});
                """
            )
            page = await ctx.new_page()
            await page.goto(f"{base}/privacy-data-map", wait_until="networkidle")
            panel = page.locator("privacy-data-map-panel")
            await panel.get_by_text("Record of processing").first.wait_for()
            await page.wait_for_timeout(1500)
            # The card about unchecked entries would push the table out of the picture.
            close = panel.locator('button[data-action="close-needs-review"]')
            if await close.count():
                await close.first.click()
                await page.wait_for_timeout(1000)
            save(await panel.screenshot(), f"panel-record-{theme}", 1010)
            cats = panel.locator("section.card", has_text="What leaves, by category")
            save(await cats.last.screenshot(), f"panel-categories-{theme}")
            for view in ("automations", "exposures"):
                await panel.locator(f'button[data-value="{view}"]').first.click()
                await page.wait_for_timeout(800)
                # What you send opens with its recent changes: the picture is of the list.
                only = "section.sent-now" if view == "automations" else "section.card"
                card = panel.locator(only).first
                save(await card.screenshot(), f"panel-{view}-{theme}")
            await ctx.close()
        await browser.close()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://localhost:8123")
    parser.add_argument("--user", default="demo")
    parser.add_argument("--password-file", required=True)
    args = parser.parse_args()
    password = Path(args.password_file).read_text().strip()
    asyncio.run(capture(args.url, tokens(args.url, args.user, password)))


if __name__ == "__main__":
    main()
