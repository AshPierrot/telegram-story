"""The ``outline`` command's report: chapter dates and counts, for tuning the settings.

It shows when chapters happened and how big they are, never names, IDs or message text.
"""

from __future__ import annotations

from datetime import datetime
from statistics import median

from .story import Story, chapter_counts

DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August",
          "September", "October", "November", "December")
OTHER_GAPS = (2, 3, 4, 5, 6, 8, 12, 24)


def render_outline(story: Story) -> str:
    chapters = story.chapters
    zone = story.zone
    main = [m for c in chapters for m in c.messages]
    stats = [c.stats for c in chapters]
    side_chats = {s.chat_id for c in chapters for s in c.side}
    gap_h = story.gap_seconds / 3600
    lines = [
        "telegram-story outline: dates and counts only. No names, IDs or message text.",
        f"Times are in {zone.key}. A new chapter starts after more than {_hours(gap_h)} of "
        "silence.",
        "",
    ]

    def row(label: str, value: str) -> None:
        lines.append(f"{label:<16}{value}")

    row("Main chat", f"{len(main):,} messages, {_day(stats[0].start, zone)} – "
        f"{_day(stats[-1].end, zone)}")
    recaps = sum(1 for c in chapters if c.recap)
    days = len({datetime.fromtimestamp(m.ts, zone).date() for m in main})
    row("Chapters", f"{len(chapters):,} on {days:,} different days · {recaps:,} "
        f"{'opens' if recaps == 1 else 'open'} with a recap")
    sizes = [len(c.messages) for c in chapters]
    row("  messages", f"median {median(sizes):g} · largest {max(sizes):,} · "
        f"{sizes.count(1):,} with a single message")
    lengths = [s.length for s in stats]
    row("  length", f"median {_dur(int(median(lengths)))} · longest {_dur(max(lengths))}")
    side_total = sum(s.side_messages for s in stats)
    row("Side messages", f"{side_total:,} placed, from {len(side_chats):,} of "
        f"{len(story.side_chats):,} private chats")
    row("  meanwhile", "most between two main-chat messages: "
        f"{max((s.largest_meanwhile for s in stats), default=0):,}")

    counts = chapter_counts(main, OTHER_GAPS)
    lines.append("")
    lines.append("Chapters with other gap settings:")
    lines.append("  " + " · ".join(
        f"{_hours(h)} → {n:,}" + (" (now)" if h == gap_h else "") for h, n in counts.items()))

    header = (f"  {'#':>5}  {'starts':<13} {'ends':<13} {'length':>12}  {'msgs':>5} "
              f"{'you':>5} {'them':>5} {'side':>5} {'chats':>5} {'recap':>5}  silence before")
    month = None
    prev_end = None
    for c in chapters:
        start = datetime.fromtimestamp(c.stats.start, zone)
        if (start.year, start.month) != month:
            month = (start.year, start.month)
            lines += ["", f"{MONTHS[start.month - 1]} {start.year}", header]
        s = c.stats
        silence = _dur(s.start - prev_end) if prev_end is not None else ""
        lines.append(
            f"  {c.number:>5}  {_stamp(s.start, zone):<13} {_stamp(s.end, zone):<13} "
            f"{_dur(s.length):>12}  {len(c.messages):>5} {s.from_you:>5} {s.from_them:>5} "
            f"{s.side_messages:>5} {s.side_chats:>5} {len(c.recap) or '':>5}  {silence}"
        )
        prev_end = s.end
    return "\n".join(lines) + "\n"


def _day(ts: int, zone) -> str:
    d = datetime.fromtimestamp(ts, zone)
    return f"{DAYS[d.weekday()]} {d.day} {MONTHS[d.month - 1][:3]} {d.year}"


def _stamp(ts: int, zone) -> str:
    d = datetime.fromtimestamp(ts, zone)
    return f"{DAYS[d.weekday()]} {d.day:>2}, {d:%H:%M}"


def _hours(h: float) -> str:
    return f"{h:g} h"


def _dur(seconds: int) -> str:
    minutes = seconds // 60
    if minutes < 1:
        return "<1 min"
    if minutes < 60:
        return f"{minutes} min"
    hours, minutes = divmod(minutes, 60)
    if hours < 24:
        return f"{hours} h {minutes:02d} min"
    days, hours = divmod(hours, 24)
    return f"{days} d {hours} h"
