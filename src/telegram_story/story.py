"""Chapters and side messages: the structure of the book, before anything is rendered.

- The main chat is split into **chapters** wherever it goes quiet for longer than the gap
  setting (5 hours by default).
- A chapter that starts on the same calendar day as the previous one ended opens with a
  **recap**: the last few messages from before the break.
- **Side messages** from other private chats are kept when they fall inside a chapter, or within
  a margin before its first or after its last message. Each one sits between the two main-chat
  messages it was sent between.
"""

from __future__ import annotations

from bisect import bisect_right
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from zoneinfo import ZoneInfo

from .model import Chat, Message
from .reader import FULL, SINGLE_CHAT, ExportReader
from .settings import Settings

# Only private chats with people feed the side messages for now: no groups, bots or Saved
# Messages.
SIDE_CHAT_TYPES = frozenset({"personal_chat"})


class StoryError(Exception):
    """The exports or settings can't be turned into a story, with a reason a person can act on."""


@dataclass(frozen=True, slots=True)
class Moment:
    """One main-chat message, and the side messages sent after it but before the next one."""

    main: Message
    meanwhile: tuple[Message, ...] = ()


@dataclass(frozen=True, slots=True)
class ChapterStats:
    start: int  # first main-chat message, UTC unix time
    end: int  # last main-chat message
    days: int  # calendar days it touches, in the story's time zone
    messages: int  # main-chat messages, not counting calls and other service messages
    from_you: int
    from_them: int
    words: int
    calls: int
    call_seconds: int
    media: dict[str, int]  # kind -> count, main chat only
    side_messages: int
    side_chats: int
    longest_reply_you: int | None  # longest time you took to answer, in seconds
    longest_reply_them: int | None
    busiest_hour: int | None  # local hour (0-23) with the most messages
    largest_meanwhile: int  # most side messages between two main-chat messages

    @property
    def length(self) -> int:
        return self.end - self.start


@dataclass(frozen=True)
class Chapter:
    number: int  # from 1
    messages: tuple[Message, ...]  # the main chat, in order
    recap: tuple[Message, ...]  # last messages of the previous chapter, or empty
    lead_in: tuple[Message, ...]  # side messages in the margin before the first main message
    moments: tuple[Moment, ...]
    stats: ChapterStats

    @property
    def side(self) -> list[Message]:
        return [*self.lead_in, *(s for m in self.moments for s in m.meanwhile)]


@dataclass(frozen=True)
class Story:
    main_chat: Chat
    owner: str  # the exporting account as a sender, e.g. "user123"
    zone: ZoneInfo
    gap_seconds: int
    chapters: tuple[Chapter, ...]
    side_chats: dict[int, Chat]  # every private chat that was checked for side messages


# ── Building from the exports ────────────────────────────────────────────────────────────


def build_story(settings: Settings, progress: bool = False) -> Story:
    main_reader = ExportReader(settings.main_export, progress)
    full_reader = ExportReader(settings.full_export, progress)
    _check_kinds(main_reader, full_reader)

    main_chat, main_messages = read_main(main_reader)
    owner = find_owner(full_reader, main_chat, main_messages)
    groups = split_chapters(main_messages, settings.gap_seconds)
    side_chats, side = read_side(full_reader, main_chat.id, windows(groups, settings.margin_seconds))
    chapters = assemble(groups, side, owner, settings.zone, settings.recap_messages,
                        settings.margin_seconds)
    return Story(main_chat, owner, settings.zone, settings.gap_seconds, tuple(chapters), side_chats)


def _check_kinds(main: ExportReader, full: ExportReader) -> None:
    if main.kind == FULL and full.kind == SINGLE_CHAT:
        raise StoryError(
            "The two exports are swapped in the settings: exports.full should be the full "
            "export (DataExport_…) and exports.main the main chat's export (ChatExport_…)."
        )
    if main.kind != SINGLE_CHAT:
        raise StoryError(
            "exports.main should be the main chat's own export: open the chat → ⋮ → "
            "Export chat history."
        )
    if full.kind != FULL:
        raise StoryError(
            "exports.full should be the full export: Settings → Advanced → Export Telegram data."
        )


def read_main(reader: ExportReader) -> tuple[Chat, list[Message]]:
    chat: Chat | None = None
    messages: list[Message] = []
    for item in reader.items():
        if isinstance(item, Chat):
            chat = item
        else:
            messages.append(item)
    if chat is None or not messages:
        raise StoryError("The main chat's export has no messages.")
    messages.sort(key=_order)
    return chat, messages


def find_owner(full: ExportReader, main_chat: Chat, main_messages: Sequence[Message]) -> str:
    """Which sender is you: from the account information, or else from the main chat."""
    user_id = full.owner_id()
    if user_id is not None:
        return f"user{user_id}"
    # In a private chat there are two people. The other one's user ID is the chat's ID.
    others = {m.sender for m in main_messages if m.sender and m.sender != f"user{main_chat.id}"}
    if main_chat.type == "personal_chat" and len(others) == 1:
        return others.pop()
    raise StoryError(
        "Couldn't tell which messages are yours: the full export has no account information. "
        'Export again with "Account information" ticked.'
    )


def read_side(reader: ExportReader, main_chat_id: int,
              wins: Sequence[tuple[int, int]]) -> tuple[dict[int, Chat], list[Message]]:
    """Private-chat messages that fall inside any window, streamed from the full export."""

    def want(chat: Chat) -> bool:
        return chat.type in SIDE_CHAT_TYPES and chat.id != main_chat_id

    chats: dict[int, Chat] = {}
    out: list[Message] = []
    if not wins:
        return chats, out
    starts = [w[0] for w in wins]
    lo, hi = wins[0][0], wins[-1][1]
    for item in reader.items(want):
        if isinstance(item, Chat):
            if want(item):
                chats[item.id] = item
            continue
        if lo <= item.ts <= hi and _window_of(item.ts, starts, wins) is not None:
            out.append(item)
    out.sort(key=_order)
    return chats, out


# ── The pure part: everything below works on plain lists, for easy testing ─────────────────


def split_chapters(messages: Sequence[Message], gap_seconds: int) -> list[list[Message]]:
    """Split time-ordered messages wherever the silence is longer than ``gap_seconds``."""
    groups: list[list[Message]] = []
    for m in messages:
        if groups and m.ts - groups[-1][-1].ts <= gap_seconds:
            groups[-1].append(m)
        else:
            groups.append([m])
    return groups


def windows(groups: Sequence[Sequence[Message]], margin: int) -> list[tuple[int, int]]:
    return [(g[0].ts - margin, g[-1].ts + margin) for g in groups]


def chapter_counts(messages: Sequence[Message], gap_hours: Iterable[float]) -> dict[float, int]:
    """How many chapters each gap setting would give. For tuning without reading anything."""
    gaps = [b.ts - a.ts for a, b in zip(messages, messages[1:])]
    return {h: 1 + sum(g > h * 3600 for g in gaps) if messages else 0 for h in gap_hours}


def assemble(groups: Sequence[Sequence[Message]], side: Sequence[Message], owner: str,
             zone: ZoneInfo, recap_messages: int, margin: int) -> list[Chapter]:
    wins = windows(groups, margin)
    starts = [w[0] for w in wins]
    per_chapter: list[list[Message]] = [[] for _ in groups]
    for s in side:
        i = _window_of(s.ts, starts, wins)
        if i is None:
            continue
        # With a wide margin two windows can overlap: pick the closer chapter.
        if i > 0 and s.ts <= wins[i - 1][1]:
            if s.ts - groups[i - 1][-1].ts < groups[i][0].ts - s.ts:
                i -= 1
        per_chapter[i].append(s)

    chapters = []
    for n, (group, side_msgs) in enumerate(zip(groups, per_chapter)):
        recap: tuple[Message, ...] = ()
        if n > 0 and recap_messages > 0:
            prev = groups[n - 1]
            if _local_date(prev[-1].ts, zone) == _local_date(group[0].ts, zone):
                recap = tuple(prev[-recap_messages:])
        lead_in, moments = arrange(group, sorted(side_msgs, key=_order))
        stats = chapter_stats(group, lead_in, moments, owner, zone)
        chapters.append(Chapter(n + 1, tuple(group), recap, lead_in, moments, stats))
    return chapters


def arrange(main: Sequence[Message],
            side: Sequence[Message]) -> tuple[tuple[Message, ...], tuple[Moment, ...]]:
    """Put each side message after the main-chat message it followed."""
    lead_in: list[Message] = []
    buckets: list[list[Message]] = [[] for _ in main]
    keys = [_order(m) for m in main]
    for s in side:
        i = bisect_right(keys, _order(s)) - 1
        (lead_in if i < 0 else buckets[i]).append(s)
    moments = tuple(Moment(m, tuple(b)) for m, b in zip(main, buckets))
    return tuple(lead_in), moments


def chapter_stats(main: Sequence[Message], lead_in: Sequence[Message],
                  moments: Sequence[Moment], owner: str, zone: ZoneInfo) -> ChapterStats:
    regular = [m for m in main if not m.is_service]
    calls = [m for m in main if m.action == "phone_call"]
    side = [*lead_in, *(s for m in moments for s in m.meanwhile)]

    # Reply time: from the last message of one person to the first message of the other.
    # Calls count as turns too: answering "call?" with a call is a reply.
    reply_you = reply_them = None
    prev: Message | None = None
    for m in main:
        if m.sender is None:
            continue
        if prev is not None and m.sender != prev.sender:
            wait = m.ts - prev.ts
            if m.sender == owner:
                reply_you = max(reply_you or 0, wait)
            else:
                reply_them = max(reply_them or 0, wait)
        prev = m

    hours = Counter(datetime.fromtimestamp(m.ts, zone).hour for m in regular)
    busiest = min(hours, key=lambda h: (-hours[h], h)) if hours else None
    start, end = main[0].ts, main[-1].ts
    return ChapterStats(
        start=start,
        end=end,
        days=(_local_date(end, zone) - _local_date(start, zone)).days + 1,
        messages=len(regular),
        from_you=sum(m.sender == owner for m in regular),
        from_them=sum(m.sender != owner for m in regular),
        words=sum(len(m.text.split()) for m in regular),
        calls=len(calls),
        call_seconds=sum(m.call_duration or 0 for m in calls),
        media=dict(Counter(m.media.kind for m in regular if m.media)),
        side_messages=len(side),
        side_chats=len({s.chat_id for s in side}),
        longest_reply_you=reply_you,
        longest_reply_them=reply_them,
        busiest_hour=busiest,
        largest_meanwhile=max([len(lead_in), *(len(m.meanwhile) for m in moments)]),
    )


def _window_of(ts: int, starts: Sequence[int], wins: Sequence[tuple[int, int]]) -> int | None:
    """Index of the last window that starts at or before ``ts`` and still contains it."""
    i = bisect_right(starts, ts) - 1
    return i if i >= 0 and ts <= wins[i][1] else None


def _order(m: Message) -> tuple[int, int]:
    # Private chats share one message counter, so the ID breaks ties within the same second.
    return (m.ts, m.id)


def _local_date(ts: int, zone: ZoneInfo) -> date:
    return datetime.fromtimestamp(ts, zone).date()
