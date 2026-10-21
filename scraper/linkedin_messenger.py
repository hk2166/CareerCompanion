"""Send one LinkedIn DM the way a person would: open the profile, read, click
Message, and type it out as a few short chat bubbles rather than one block."""

import asyncio
import random
import re

from scraper import linkedin_browser as lb
from scraper import linkedin_profile as lp

EXISTING_CHAT = "existing-chat"
UNQUALIFIED = "unqualified"

_TEXTBOX = re.compile(r"write a message", re.I)
_SEND = re.compile(r"^send$", re.I)
_CLOSE = re.compile(r"^close your (?:conversation|draft)", re.I)

# The chat box must belong to this person: look for their name in the box's
# surroundings, stopping before the profile page itself (which also has it).
_CHAT_IS_WITH = """(el, first) => {
  const main = document.querySelector('main');
  for (let n = el.parentElement; n && !(main && n.contains(main)); n = n.parentElement) {
    if (n.innerText.toLowerCase().includes(first)) return true;
  }
  return false;
}"""

# Earlier messages in that chat. LinkedIn's class names, so best effort: if
# they change, this finds nothing and the chat is treated as new.
_THREAD = """(el, first) => {
  const main = document.querySelector('main');
  let chat = null;
  for (let n = el.parentElement; n && !(main && n.contains(main)); n = n.parentElement) {
    if (n.innerText.toLowerCase().includes(first)) { chat = n; break; }
  }
  if (!chat) return '';
  let items = chat.querySelectorAll('.msg-s-event-listitem__body');
  if (!items.length) items = chat.querySelectorAll('.msg-s-message-list__event');
  return [...items].map(e => e.innerText.trim()).filter(Boolean).join('\\n');
}"""


def _norm(text):
    return " ".join((text or "").split())


def split_parts(message):
    """Each paragraph of a DM is its own chat bubble."""
    return [p.strip() for p in re.split(r"\n\s*\n", message or "") if p.strip()]


async def open_profile(page, human, item):
    """Open the person's profile and check it's really theirs: '' or the problem.
    Raises lb.Blocked if LinkedIn pushes back."""
    name = item["name"]
    lb.status(f"Opening {name}'s profile")
    await page.goto(item["profile_url"], wait_until="domcontentloaded", timeout=60000)
    await human.pause(2.5, 6.0)
    if why := await lb.blocked(page):
        raise lb.Blocked(why)
    # The page title is "Simon Shu | LinkedIn"; the profile has no <h1> any more.
    title = ""
    for _ in range(40):
        title = await page.title()
        if "|" in title:
            break
        await asyncio.sleep(0.5)
    if (name.split() or [""])[0].lower() not in title.lower():
        return f"the profile page is titled '{title}', not {name}"
    lb.status(f"Reading {name}'s profile")
    return ""


async def send_one(page, human, item, on_part, qualifies=None):
    """Returns (problem, detail): problem is '' when every part went out,
    EXISTING_CHAT when there's already a conversation (detail: that chat),
    UNQUALIFIED when qualifies(experience_text, education_text) says no
    (detail: why), else why it stopped (detail: any earlier chat).
    on_part(index, text) is called the moment each part is sent; parts already
    sent (item['parts_sent']) are skipped, so nothing goes out twice.
    Raises lb.Blocked if LinkedIn pushes back."""
    name = item["name"]
    first = (name.split() or [""])[0].lower()
    if problem := await open_profile(page, human, item):
        return problem, ""
    if qualifies:
        ok, note = qualifies(*await lp.read_sections(page, human))
        if not ok:
            return UNQUALIFIED, note
    else:
        await human.glance()

    # Exactly "Message" (or "Message <this person>"): the sidebars carry links
    # like "Message Chanel Jones" for other people.
    own = re.compile(rf"^message(?:\s+{re.escape(name)})?\s*$", re.I)
    main = page.locator("main")
    button = (main.get_by_role("link", name=own)
              .or_(main.get_by_role("button", name=own))).filter(visible=True)
    if not await button.count():
        return "no Message button (not a 1st-degree connection, or messaging is off)", ""
    await human.click(button.first)

    box = page.get_by_role("textbox", name=_TEXTBOX).filter(visible=True).last
    await box.wait_for(state="visible", timeout=20000)
    await human.pause(0.8, 2.0)
    if not await box.evaluate(_CHAT_IS_WITH, first):
        return f"couldn't confirm the open chat is with {name}; not sent", ""
    thread = await box.evaluate(_THREAD, first)
    start = item.get("parts_sent") or 0
    if thread and not start and not item.get("allow_existing"):
        return EXISTING_CHAT, thread
    if _norm(await box.inner_text()):
        return "the message box already had text in it; left it alone", thread

    chunks = split_parts(item["message"])
    for i in range(start, len(chunks)):
        if i > start:
            lb.status(f"About to type the next message to {name}")
            await human.pause(2.5, 8.0)  # the gap between someone's chat bubbles
        await human.click(box)
        await human.pause(0.3, 1.0)
        lb.status(f"Typing to {name} ({i + 1}/{len(chunks)})")
        await human.type(chunks[i])
        if _norm(await box.inner_text()) != _norm(chunks[i]):
            return f"what got typed for part {i + 1} doesn't match; stopped there", thread
        await human.pause(0.6, 2.0)
        send = page.get_by_role("button", name=_SEND).filter(visible=True).last
        if not await send.is_enabled():
            return f"the Send button stayed disabled on part {i + 1}", thread
        await human.click(send)
        for _ in range(24):
            await asyncio.sleep(0.5)
            if not _norm(await box.inner_text()):
                break
        else:
            return f"part {i + 1} didn't clear after Send; check the chat before retrying", thread
        on_part(i, chunks[i])
    return "", thread


async def close_chat(page, human):
    """After a send: close the chat bubble, then check LinkedIn didn't push back."""
    await human.pause(1.0, 2.5)
    close = page.get_by_role("button", name=_CLOSE).filter(visible=True)
    if await close.count():
        await human.click(close.last)
    if why := await lb.blocked(page):
        raise lb.Blocked(why)


async def idle(page, human, seconds, stop):
    """Wait between people. Sometimes scroll the feed for part of it, like a person would."""
    if random.random() < 0.35 and seconds > 40:
        browse = random.uniform(15, min(60, seconds / 2))
        lb.status("Scrolling the feed between messages")
        await page.goto(lb.FEED_URL, wait_until="domcontentloaded", timeout=60000)
        loop = asyncio.get_running_loop()
        end = loop.time() + browse
        while loop.time() < end:
            if stop.is_set():
                raise lb.Stopped()
            await human.scroll()
        seconds -= browse
    lb.status(f"Waiting {seconds:.0f}s before the next person")
    await lb.wait(seconds, stop)
