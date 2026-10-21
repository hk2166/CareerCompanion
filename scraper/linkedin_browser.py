"""One logged-in LinkedIn browser session: human-like input and a live view for the dashboard."""

import asyncio
import base64
import json
import math
import random
import re
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
PROFILE_DIR = ROOT / ".linkedin_profile"
DATA_DIR = ROOT / "data"
SESSION_FILE = DATA_DIR / "linkedin_session.json"
FEED_URL = "https://www.linkedin.com/feed/"

# What the dashboard's live view shows. Written from the browser thread, read by
# the web server; single-key assignments only, so no lock is needed.
LIVE = {"active": False, "seq": 0, "frame": None, "w": 1280, "h": 800,
        "x": 0.0, "y": 0.0, "clicks": 0, "label": ""}

_BLOCK_PATHS = ("/checkpoint", "/authwall", "/uas/login", "/login")
_BLOCK_TEXT = re.compile(
    r"unusual activity|temporarily restricted|restricted your account|"
    r"verify (?:that )?you'?re (?:a )?human|quick security check|"
    r"reached the (?:weekly|monthly) limit", re.I)


class Blocked(Exception):
    """LinkedIn showed a checkpoint, restriction or limit page: stop everything."""


class Stopped(Exception):
    """The user pressed Stop."""


def status(text):
    LIVE["label"] = text


class Human:
    """Mouse, scroll and keyboard input that moves along curves at uneven speed."""

    def __init__(self, page):
        self.page = page
        self.x, self.y = 0.0, 0.0  # Playwright's cursor starts at the top-left corner

    async def pause(self, lo=0.4, hi=1.6):
        await asyncio.sleep(random.uniform(lo, hi))

    async def move_to(self, x, y):
        x0, y0 = self.x, self.y
        dx, dy = x - x0, y - y0
        dist = math.hypot(dx, dy)
        spread = max(40.0, dist * 0.35)
        c1 = (x0 + dx * random.uniform(0.2, 0.4) + random.uniform(-spread, spread),
              y0 + dy * random.uniform(0.2, 0.4) + random.uniform(-spread, spread))
        c2 = (x0 + dx * random.uniform(0.6, 0.8) + random.uniform(-spread, spread),
              y0 + dy * random.uniform(0.6, 0.8) + random.uniform(-spread, spread))
        steps = max(12, int(dist / random.uniform(8, 14)))
        for i in range(1, steps + 1):
            t = i / steps
            t = t * t * (3 - 2 * t)  # slow start, fast middle, slow stop
            u = 1 - t
            px = u**3 * x0 + 3 * u * u * t * c1[0] + 3 * u * t * t * c2[0] + t**3 * x
            py = u**3 * y0 + 3 * u * u * t * c1[1] + 3 * u * t * t * c2[1] + t**3 * y
            jitter = 0.8 if i < steps else 0.0
            px += random.uniform(-jitter, jitter)
            py += random.uniform(-jitter, jitter)
            await self.page.mouse.move(px, py)
            LIVE["x"], LIVE["y"] = px, py
            await asyncio.sleep(random.uniform(0.004, 0.018))
        self.x, self.y = x, y

    async def scroll(self):
        vw, vh = await self.page.evaluate("[innerWidth, innerHeight]")
        await self.move_to(random.uniform(vw * 0.3, vw * 0.7), random.uniform(vh * 0.3, vh * 0.75))
        for _ in range(random.randint(3, 7)):
            await self.page.mouse.wheel(0, random.uniform(70, 260))
            await asyncio.sleep(random.uniform(0.05, 0.35))
        if random.random() < 0.15:
            await self.page.mouse.wheel(0, -random.uniform(80, 250))
        await self.pause(*random.choice([(0.8, 2.0), (0.8, 2.0), (0.8, 2.0), (2.5, 6.0)]))

    async def glance(self):
        """Scroll down a little and back, like skimming a profile before acting."""
        ticks = [random.uniform(80, 200) for _ in range(random.randint(2, 4))]
        for dy in ticks:
            await self.page.mouse.wheel(0, dy)
            await asyncio.sleep(random.uniform(0.1, 0.4))
        await self.pause(1.0, 3.0)
        for dy in reversed(ticks):
            await self.page.mouse.wheel(0, -dy)
            await asyncio.sleep(random.uniform(0.1, 0.3))
        await self.pause(0.5, 1.2)

    async def click(self, locator):
        await locator.scroll_into_view_if_needed()
        await self.pause(0.3, 0.9)
        box = await locator.bounding_box()
        if not box:
            return False
        await self.move_to(box["x"] + box["width"] * random.uniform(0.3, 0.7),
                           box["y"] + box["height"] * random.uniform(0.3, 0.7))
        await self.pause(0.15, 0.5)
        await self.page.mouse.click(self.x, self.y)
        LIVE["clicks"] += 1
        return True

    async def type(self, text):
        """Per-key delays around ~90ms, longer after punctuation, and the odd
        pause between words. Newlines are Shift+Enter: Enter can send the message."""
        for ch in text:
            if ch == "\n":
                await self.page.keyboard.press("Shift+Enter")
            else:
                await self.page.keyboard.type(ch)
            delay = random.lognormvariate(math.log(0.09), 0.5)
            if ch in ".,!?":
                delay += random.uniform(0.2, 0.7)
            elif ch == " " and random.random() < 0.07:
                delay += random.uniform(0.5, 1.6)
            await asyncio.sleep(min(delay, 2.5))


async def wait(seconds, stop=None):
    """Sleep in short steps so Stop takes effect within a second."""
    loop = asyncio.get_running_loop()
    end = loop.time() + seconds
    while (left := end - loop.time()) > 0:
        if stop and stop.is_set():
            raise Stopped()
        await asyncio.sleep(min(1.0, left))


async def blocked(page):
    """Why LinkedIn is pushing back right now, or ''."""
    path = urlparse(page.url).path
    if path.startswith(_BLOCK_PATHS):
        return f"LinkedIn redirected to {path}"
    text = await page.evaluate("document.body ? document.body.innerText.slice(0, 6000) : ''")
    m = _BLOCK_TEXT.search(text)
    return f"LinkedIn shows \"{m.group(0)}\"" if m else ""


def logged_in(url):
    return urlparse(url).path.startswith(("/feed", "/mynetwork", "/in/"))


def session_status():
    if not SESSION_FILE.exists():
        return {"connected": False, "checked_at": None}
    return json.loads(SESSION_FILE.read_text())


def _mark_session(connected):
    DATA_DIR.mkdir(exist_ok=True)
    tmp = SESSION_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps({"connected": connected,
                               "checked_at": datetime.now().strftime("%Y-%m-%d %H:%M")}))
    tmp.replace(SESSION_FILE)


async def ensure_logged_in(page, headless, log, wait_s=300):
    await page.goto(FEED_URL, wait_until="domcontentloaded", timeout=60000)
    if logged_in(page.url):
        return
    if headless:
        raise RuntimeError("Not logged in. Run once with --login to sign in in a visible window.")
    status("Waiting for you to sign in")
    log(f"Sign in to LinkedIn in the browser window (2FA is fine). Waiting up to {wait_s // 60} min...")
    await page.wait_for_url(logged_in, timeout=wait_s * 1000)


async def _start_live(cdp):
    async def on_frame(params):
        meta = params.get("metadata") or {}
        LIVE["frame"] = base64.b64decode(params["data"])
        LIVE["w"] = meta.get("deviceWidth") or LIVE["w"]
        LIVE["h"] = meta.get("deviceHeight") or LIVE["h"]
        LIVE["seq"] += 1
        try:
            await cdp.send("Page.screencastFrameAck", {"sessionId": params["sessionId"]})
        except Exception:
            pass  # the browser is closing

    cdp.on("Page.screencastFrame", on_frame)
    await cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 70,
                                            "maxWidth": 1280, "maxHeight": 900})


@asynccontextmanager
async def session(*, headless=False, log=print):
    """Yields (page, human) on a logged-in LinkedIn page, streaming frames to LIVE."""
    # Imported here so the web app still starts where Playwright isn't installed (Render).
    from playwright.async_api import async_playwright

    async with async_playwright() as p:
        ctx = await p.chromium.launch_persistent_context(
            str(PROFILE_DIR), headless=headless, no_viewport=True,
            args=["--disable-blink-features=AutomationControlled",
                  "--window-size=1280,860",
                  # Keep painting when the window is behind others, or the live view freezes.
                  "--disable-backgrounding-occluded-windows",
                  "--disable-renderer-backgrounding",
                  "--disable-background-timer-throttling"])
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        LIVE.update(active=True, frame=None, label="Opening LinkedIn")
        try:
            await _start_live(await ctx.new_cdp_session(page))
            try:
                await ensure_logged_in(page, headless, log)
            except Exception:
                _mark_session(False)
                raise
            _mark_session(True)
            yield page, Human(page)
        finally:
            LIVE.update(active=False, label="")
            await ctx.close()
