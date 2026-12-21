"""Generate a fake pair of Telegram Desktop exports for development and tests.

Everything here is invented. It writes the two exports the README recommends:
- ``full_export/``: every chat, text only (media replaced by Telegram's "not included" note);
- ``main_export/``: only the main chat, with its media files.

The story is scripted so every case in the design shows up: a reply that takes 15 minutes
while you text a friend, a talk past midnight, a "good night" at 4 am and "good morning" at
11 am on the same day, a break across midnight, a four-day silence, calls, edits, replies,
forwards, formatted text, deleted accounts, a bot, a group and Saved Messages.

Story times are local times at UTC+5. The readable "date" fields are deliberately written at
UTC+1, the way a real export uses the exporting computer's zone, so code that reads "date"
instead of "date_unixtime" fails the tests.
"""

from __future__ import annotations

import json
import math
import random
import struct
import zlib
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

STORY_TZ = timezone(timedelta(hours=5))
EXPORT_MACHINE_TZ = timezone(timedelta(hours=1))
FIRST_MESSAGE_ID = 48_200
NOT_INCLUDED = "(File not included. Change data exporting settings to download.)"


@dataclass(frozen=True)
class Person:
    id: int
    first_name: str | None  # None = deleted account
    last_name: str = ""

    @property
    def name(self) -> str | None:
        if self.first_name is None:
            return None
        return f"{self.first_name} {self.last_name}".strip()


ME = Person(100_000_001, "Sam", "Fake")
MAIN = Person(200_000_001, None)  # the main chat: a deleted account
ALEX = Person(200_000_002, "Alex")
GHOST = Person(200_000_003, None)  # a friend whose account was deleted too
JORDAN = Person(200_000_004, "Jordan")
TAYLOR = Person(200_000_005, "Taylor", "Work")
ROBIN = Person(200_000_006, "Robin")  # only talks in 2020, far outside the story
BOT = Person(300_000_001, "Weather Bot")
GROUP_ID = 400_000_001

# chat key -> (chat id, type, name)
CHATS: dict[str, tuple[int, str, str | None]] = {
    "main": (MAIN.id, "personal_chat", MAIN.name),
    "alex": (ALEX.id, "personal_chat", ALEX.name),
    "ghost": (GHOST.id, "personal_chat", GHOST.name),
    "jordan": (JORDAN.id, "personal_chat", JORDAN.name),
    "taylor": (TAYLOR.id, "personal_chat", TAYLOR.name),
    "robin": (ROBIN.id, "personal_chat", ROBIN.name),
    "bot": (BOT.id, "bot_chat", BOT.name),
    "group": (GROUP_ID, "private_group", "Old Friends"),
    "saved": (ME.id, "saved_messages", None),
}

# The scripted story: (local time, chat, sender, text, extras). With a 5-hour gap it makes
# four chapters: Thu 09:00 → Fri 04:00 (past midnight), Fri 11:10 → 23:00 (same calendar day as
# the break: opens with a recap), Sat 09:00 → 10:00 (no recap: the break crossed midnight),
# and Wed 20:00 → 20:30 after four days of silence.
# Extras: label (for replies), reply (label), photo, voice (s), round (s), sticker (emoji),
# call (s), edited (local time), forwarded (name), bold (text list).
STORY: list[tuple[str, str, Person, str, dict[str, Any]]] = [
    # Thursday 1 September: the README example, then a day that runs past midnight
    ("2016-09-01 09:00", "main", ME, "Hi", {}),
    ("2016-09-01 09:03", "alex", ME, "I just texted her", {}),
    ("2016-09-01 09:04", "alex", ALEX, "let me know when she answers", {}),
    ("2016-09-01 09:15", "main", MAIN, "Hey! Sorry, just woke up", {}),
    ("2016-09-01 09:16", "main", ME, "Good morning :)", {}),
    ("2016-09-01 09:20", "main", MAIN, "look at this view", {"photo": True}),
    ("2016-09-01 09:22", "alex", ME, "she answered!!", {}),
    ("2016-09-01 09:23", "alex", ALEX, "told you", {}),
    ("2016-09-01 09:30", "main", MAIN, "", {"voice": 42}),
    ("2016-09-01 09:31", "main", ME, "haha you sound so sleepy", {}),
    ("2016-09-01 13:10", "main", MAIN, "lunch?", {"label": "lunch"}),
    ("2016-09-01 13:12", "main", ME, "can't today, sorry", {"reply": "lunch"}),
    ("2016-09-01 13:40", "jordan", JORDAN, "did you see the match yesterday?", {}),
    ("2016-09-01 17:55", "main", ME, "free now", {}),  # 4 h 43 min later: same chapter
    ("2016-09-01 18:00", "main", MAIN, "call?", {}),
    ("2016-09-01 18:01", "main", ME, "", {"call": 300}),
    ("2016-09-01 22:30", "main", MAIN, "are you still up?", {}),
    ("2016-09-01 23:40", "main", ME, "yes", {}),
    ("2016-09-02 00:30", "main", MAIN, "tell me something nobody knows about you", {}),
    ("2016-09-02 01:15", "main", ME, "I once missed a train because I was reading on the "
     "platform. Twice in one week, actually. The second time on purpose.", {}),
    ("2016-09-02 03:55", "main", MAIN, "good night", {}),
    ("2016-09-02 04:00", "main", ME, "good night 🌙", {}),
    # Friday 2 September, 7 h 10 min later on the same calendar day: new chapter with recap
    ("2016-09-02 11:10", "main", MAIN, "good morning", {}),
    ("2016-09-02 11:12", "ghost", ME, "she wrote first today", {}),
    ("2016-09-02 11:14", "ghost", GHOST, "finally", {}),
    ("2016-09-02 11:30", "main", MAIN, "", {"round": 12}),
    ("2016-09-02 11:45", "main", ME, "", {"sticker": "😂"}),
    ("2016-09-02 12:00", "main", MAIN, "see you tonight?", {}),
    ("2016-09-02 16:30", "main", ME, "yes, 8pm", {}),
    ("2016-09-02 19:50", "main", ME, "on my way", {}),
    ("2016-09-02 23:00", "main", MAIN, "good night", {}),
    # Saturday 3 September, 10 h later across midnight: new chapter, no recap
    ("2016-09-03 09:00", "main", ME, "morning", {}),
    ("2016-09-03 09:05", "main", MAIN, "morning! yesterday was fun",
     {"edited": "2016-09-03 09:07"}),
    ("2016-09-03 09:06", "main", MAIN, "a dog that looks like you", {"forwarded": "Funny Pics"}),
    ("2016-09-03 09:10", "main", ME, "", {"bold": ["Look at ", ("bold", "this"), " later"]}),
    ("2016-09-03 10:00", "main", MAIN, "ok", {}),
    # Four days of silence, then Wednesday 7 September
    ("2016-09-07 20:00", "main", MAIN, "sorry, been busy", {}),
    ("2016-09-07 20:02", "alex", ME, "she's back", {}),
    ("2016-09-07 20:05", "main", ME, "no worries!", {}),
    ("2016-09-07 20:30", "main", MAIN, "talk tomorrow", {}),
]

WORDS = (
    "ok sure maybe tomorrow later lunch coffee work meeting game match tonight weekend "
    "train bus late early movie music book call home soon thanks great funny really"
).split()


@dataclass
class _Msg:
    ts: int
    chat: str
    sender: Person
    text: str
    extras: dict[str, Any] = field(default_factory=dict)
    id: int = 0


def make_fake_exports(out_dir: Path, filler: int = 0, seed: int = 2016) -> None:
    """Write ``full_export/``, ``main_export/`` and a ``story.toml`` for them under ``out_dir``.

    ``filler`` adds that many random messages across extra chats and years, to test speed
    and memory on a large export. The default (0) makes the small fixture set.
    """
    rng = random.Random(seed)
    chats = dict(CHATS)
    msgs = [_Msg(_ts(t), c, s, text, x) for t, c, s, text, x in STORY]
    msgs += _background(rng)
    msgs += _filler(rng, filler, chats)

    # Private chats and basic groups share one message counter per account.
    msgs.sort(key=lambda m: m.ts)
    for i, m in enumerate(msgs):
        m.id = FIRST_MESSAGE_ID + i
    labels = {m.extras["label"]: m.id for m in msgs if "label" in m.extras}

    by_chat: dict[str, list[_Msg]] = {key: [] for key in chats}
    for m in msgs:
        by_chat[m.chat].append(m)

    # Full export: everything, text only.
    full = out_dir / "full_export"
    full.mkdir(parents=True, exist_ok=True)
    order = sorted(chats, key=lambda k: (k != "saved", -max((m.ts for m in by_chat[k]), default=0)))
    root = {
        "about": "Here is the data you requested. Remember: Telegram is ad free, it doesn't "
        "sell your data, and Telegram Desktop doesn't upload your exports anywhere.",
        "personal_information": {
            "user_id": ME.id,
            "first_name": ME.first_name,
            "last_name": ME.last_name,
            "phone_number": "+000 00 000 0000",
        },
        "chats": {
            "about": "This page lists all chats from this export.",
            "list": [_chat_json(k, chats[k], by_chat[k], labels, None) for k in order],
        },
        "left_chats": {
            "about": "This page lists all supergroups and channels from this export that "
            "you've left.",
            "list": [],
        },
    }
    _write_json(full / "result.json", root)

    # Single-chat export of the main chat, with its media files.
    main = out_dir / "main_export"
    main.mkdir(parents=True, exist_ok=True)
    _write_json(main / "result.json", _chat_json("main", chats["main"], by_chat["main"], labels, main))

    # Settings pointing at both, so the fake can be tried right away.
    (out_dir / "story.toml").write_text(FAKE_SETTINGS, encoding="utf-8")


FAKE_SETTINGS = """\
# Settings for the fake exports, so the tool can be tried without real data:
#   uv run telegram-story outline --settings <this folder>/story.toml

[exports]
full = "full_export"
main = "main_export"

[time]
zone = "Asia/Tashkent"  # the fake story is written in UTC+5

[chapters]
gap_hours = 5
recap_messages = 2

[side_messages]
margin_minutes = 30

[book]
title = "A Fake Week"
main_name = "Main"
your_name = "You"
out = "book"
"""


def _ts(local: str) -> int:
    return int(datetime.strptime(local, "%Y-%m-%d %H:%M").replace(tzinfo=STORY_TZ).timestamp())


def _background(rng: random.Random) -> list[_Msg]:
    """Everyday chatter around the story: noise the book will have to place or leave out."""
    start = _ts("2016-09-01 00:00")
    out: list[_Msg] = []

    def some(chat: str, senders: list[Person], n: int, hours: tuple[int, int], days: int = 8):
        for _ in range(n):
            day = rng.randrange(days)
            minute = rng.randrange(hours[0] * 60, hours[1] * 60)
            ts = start + day * 86400 + minute * 60 + rng.randrange(60)
            out.append(_Msg(ts, chat, rng.choice(senders), _sentence(rng)))

    some("jordan", [ME, JORDAN], 25, (8, 24))
    some("taylor", [ME, TAYLOR], 15, (9, 18))
    some("group", [ME, ALEX, JORDAN], 20, (10, 24))
    some("bot", [BOT], 4, (7, 8))
    some("saved", [ME], 3, (12, 22))
    robin_start = _ts("2020-05-10 12:00")
    for i in range(5):
        out.append(_Msg(robin_start + i * 600, "robin", rng.choice([ME, ROBIN]), _sentence(rng)))
    return out


def _filler(rng: random.Random, n: int, chats: dict[str, tuple[int, str, str | None]]) -> list[_Msg]:
    """Many random messages in many extra chats over many years, for scale tests."""
    if n <= 0:
        return []
    people = []
    for i in range(300):
        person = Person(500_000_000 + i, None if i % 3 == 0 else f"Person {i}")
        key = f"extra{i}"
        chats[key] = (person.id, "personal_chat", person.name)
        people.append((key, person))
    start, end = _ts("2013-01-01 00:00"), _ts("2026-12-01 00:00")
    out = []
    for _ in range(n):
        key, person = rng.choice(people)
        out.append(_Msg(rng.randrange(start, end), key, rng.choice([ME, person]), _sentence(rng)))
    return out


def _sentence(rng: random.Random) -> str:
    return " ".join(rng.choice(WORDS) for _ in range(rng.randint(1, 8)))


def _chat_json(key: str, chat: tuple[int, str, str | None], msgs: list[_Msg],
               labels: dict[str, int], media_dir: Path | None) -> dict[str, Any]:
    chat_id, chat_type, name = chat
    d: dict[str, Any] = {}
    if chat_type != "saved_messages":
        d["name"] = name
    d["type"] = chat_type
    d["id"] = chat_id
    counter = {"n": 0}
    d["messages"] = [_message_json(m, labels, media_dir, counter) for m in msgs]
    return d


def _message_json(m: _Msg, labels: dict[str, int], media_dir: Path | None,
                  counter: dict[str, int]) -> dict[str, Any]:
    x = m.extras
    d: dict[str, Any] = {
        "id": m.id,
        "type": "service" if "call" in x else "message",
        "date": _machine_date(m.ts),
        "date_unixtime": str(m.ts),
    }
    if "edited" in x:
        d["edited"] = _machine_date(_ts(x["edited"]))
        d["edited_unixtime"] = str(_ts(x["edited"]))

    if "call" in x:
        d["actor"] = m.sender.name
        d["actor_id"] = f"user{m.sender.id}"
        d["action"] = "phone_call"
        d["duration_seconds"] = x["call"]
        d["discard_reason"] = "hangup"
        d["text"] = ""
        d["text_entities"] = []
        return d

    d["from"] = m.sender.name
    d["from_id"] = f"user{m.sender.id}"
    if "forwarded" in x:
        d["forwarded_from"] = x["forwarded"]
    if "reply" in x:
        d["reply_to_message_id"] = labels[x["reply"]]

    def media_file(folder: str, name: str, content: bytes) -> str:
        if media_dir is None:
            return NOT_INCLUDED
        rel = f"{folder}/{name}"
        (media_dir / folder).mkdir(parents=True, exist_ok=True)
        (media_dir / rel).write_bytes(content)
        return rel

    stamp = datetime.fromtimestamp(m.ts, EXPORT_MACHINE_TZ).strftime("%d-%m-%Y_%H-%M-%S")
    if x.get("photo"):
        counter["n"] += 1
        d["photo"] = media_file("photos", f"photo_{counter['n']}@{stamp}.jpg", _picture("view"))
        d["photo_file_size"] = 48213
        d["width"], d["height"] = 480, 360
    elif "voice" in x:
        counter["n"] += 1
        d["file"] = media_file("voice_messages", f"audio_{counter['n']}@{stamp}.ogg", b"fake voice\n")
        d["file_size"] = 30210
        d["media_type"] = "voice_message"
        d["mime_type"] = "audio/ogg"
        d["duration_seconds"] = x["voice"]
    elif "round" in x:
        counter["n"] += 1
        name = f"file_{counter['n']}@{stamp}.mp4"
        d["file"] = media_file("round_video_messages", name, b"fake round video\n")
        d["file_size"] = 402113
        d["thumbnail"] = media_file("round_video_messages", f"{name}_thumb.jpg", _picture("thumb"))
        d["thumbnail_file_size"] = 4120
        d["media_type"] = "video_message"
        d["mime_type"] = "video/mp4"
        d["duration_seconds"] = x["round"]
        d["width"], d["height"] = 240, 240
    elif "sticker" in x:
        counter["n"] += 1
        name = f"sticker_{counter['n']}.webp"
        d["file"] = media_file("stickers", name, _picture("sticker"))
        d["file_size"] = 21004
        d["thumbnail"] = media_file("stickers", f"{name}_thumb.jpg", _picture("sticker"))
        d["thumbnail_file_size"] = 3010
        d["media_type"] = "sticker"
        d["sticker_emoji"] = x["sticker"]
        d["width"], d["height"] = 512, 512

    if "bold" in x:
        parts = [p if isinstance(p, str) else {"type": p[0], "text": p[1]} for p in x["bold"]]
        d["text"] = parts
        d["text_entities"] = [
            {"type": "plain", "text": p} if isinstance(p, str) else p for p in parts
        ]
    else:
        d["text"] = m.text
        d["text_entities"] = [{"type": "plain", "text": m.text}] if m.text else []
    return d


def _picture(kind: str) -> bytes:
    """A small drawn PNG, so the fake book shows real images. Browsers go by the content, so
    the .jpg/.webp names Telegram uses still work."""
    if kind == "view":  # sunrise over water
        def px(x: int, y: int) -> tuple[int, ...]:
            if (x - 330) ** 2 + (y - 205) ** 2 < 34 ** 2:
                return (255, 222, 168)
            if y < 225:
                t = y / 225
                return (int(96 + 150 * t), int(128 + 85 * t), int(186 - 10 * t))
            t = (y - 225) / 135
            glint = 40 if abs(x - 330) < 40 - 25 * t and (y // 4) % 2 == 0 else 0
            return (int(52 - 20 * t + glint), int(84 - 30 * t + glint), int(122 - 40 * t + glint))
        return _png(480, 360, px)
    if kind == "sticker":  # a laughing face on a transparent background
        def px(x: int, y: int) -> tuple[int, ...]:
            dx, dy = x - 96, y - 96
            r = math.hypot(dx, dy)
            if r > 84:
                return (0, 0, 0, 0)
            if r > 80:
                return (196, 140, 20, 255)
            eye = any(math.hypot(x - ex, y - 76) < 10 and y < 78 for ex in (66, 126))
            mouth = dy > 12 and math.hypot(dx, dy - 12) < 46 and dy < 56
            if eye or mouth:
                return (92, 54, 20, 255)
            return (255, 205, 64, 255)
        return _png(192, 192, px, alpha=True)
    def px(x: int, y: int) -> tuple[int, ...]:  # a soft video preview
        t = (x + y) / 480
        return (int(70 + 90 * t), int(110 + 60 * t), int(140 + 40 * t))
    return _png(240, 240, px)


def _png(width: int, height: int, pixel, alpha: bool = False) -> bytes:
    rows = bytearray()
    for y in range(height):
        rows.append(0)  # no filter
        for x in range(width):
            rows.extend(pixel(x, y))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    header = struct.pack(">IIBBBBB", width, height, 8, 6 if alpha else 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
            + chunk(b"IDAT", zlib.compress(bytes(rows), 9)) + chunk(b"IEND", b""))


def _machine_date(ts: int) -> str:
    return datetime.fromtimestamp(ts, EXPORT_MACHINE_TZ).strftime("%Y-%m-%dT%H:%M:%S")


def _write_json(path: Path, data: Any) -> None:
    # Telegram Desktop indents with one space and writes non-ASCII as UTF-8.
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
