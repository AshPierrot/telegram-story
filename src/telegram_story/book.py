"""Write a Story as a local website styled like a book.

The output folder holds ``index.html`` (cover and contents), one page per chapter in
``chapters/``, the book for printing in ``print.html`` (or ``print-01.html``, ``print-02.html``…
when it's long), the stylesheet, script and fonts in ``assets/``, and the main chat's media in
``media/``. Media files are hard-linked from the export when possible (no extra disk space),
otherwise copied. Nothing in the book loads anything from the internet: a Content Security
Policy in every page blocks it.

All layout decisions are made here, in plain Python. The templates only display them.
"""

from __future__ import annotations

import math
import os
import shutil
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from importlib.resources import files
from pathlib import Path
from urllib.parse import quote

from jinja2 import Environment, PackageLoader, select_autoescape

from .fmt import DAYS, MONTHS, clock, dur, local, long_date, plural, short_date
from .model import Chat, Media, Message
from .settings import Settings, SettingsError
from .story import Chapter, Story

FOLD_AFTER = 6  # a "meanwhile" with more side messages than this folds up
PRINT_PAGES = 300  # a book longer than this many A5 pages prints in volumes of about this size
GAP_MARK = 60 * 60  # a pause this long inside a chapter gets a "… later" line
REGROUP = 10 * 60  # repeat the speaker's name after a pause this long
SIDE_COLORS = 8
DAY_STARTS = 6  # on the cover's picture a day runs from 6:00 to 6:00, so nights stay whole
QUIET_MARK = 2 * 24 * 60 * 60  # the contents mention a silence at least this long
# A side message with no text and no media in the export. Almost always a photo, sticker,
# voice message or file from an export that didn't record media at all.
NOT_IN_EXPORT = "media not in the export"
SERVICE_TEXT = {
    "pin_message": "pinned a message",
    "take_screenshot": "took a screenshot",
    "clear_history": "cleared the history",
    "joined_telegram": "joined Telegram",
    "set_messages_ttl": "changed the auto-delete timer",
    "edit_chat_theme": "changed the chat theme",
    "set_chat_wallpaper": "changed the wallpaper",
    "set_same_chat_wallpaper": "changed the wallpaper",
    "requested_phone_number": "asked for a phone number",
}


# ── What the templates get ───────────────────────────────────────────────────────────────


@dataclass
class MediaView:
    kind: str
    label: str  # what it is, in words: "Voice message · 0:42"
    src: str | None = None  # relative URL, or None when the file isn't in the book
    poster: str | None = None
    width: int | None = None
    height: int | None = None
    emoji: str | None = None


@dataclass
class SideLine:
    time: str
    mine: bool
    who: str
    text: str
    media: str | None = None


@dataclass
class SideRun:
    """Consecutive side messages from one chat."""

    chat_id: int
    chat: str
    color: int
    lines: list[SideLine]


@dataclass
class SideNote:
    runs: list[SideRun]
    count: int
    chats: int
    folded: bool


@dataclass
class Line:
    time: str
    mine: bool
    speaker: str | None  # shown when the speaker changes or after a pause
    text: str
    media: MediaView | None = None
    service: str | None = None
    reply: str | None = None
    forwarded: str | None = None
    edited: bool = False
    side: SideNote | None = None
    kind: str = "message"


@dataclass
class Divider:
    label: str
    style: str  # "day" or "gap"
    kind: str = "divider"


@dataclass
class Figure:
    value: str
    label: str
    share: float | None = None  # your part of the messages, in percent: drawn as a bar


@dataclass
class ChapterLink:
    number: int
    href: str
    title: str
    detail: str  # when it starts and how big it is
    silence: str  # how long the chat was quiet between the two chapters


@dataclass
class ChapterPage:
    number: int
    title: str
    subtitle: str
    silence: str
    day: str  # a short date for the bar at the top
    figures: list[Figure]
    extras: str | None  # media and word counts, in a quieter line under the figures
    compact: str | None
    recap: list[Line]
    lead_in: SideNote | None
    items: list[Line | Divider]
    prev: ChapterLink | None = None
    next: ChapterLink | None = None


@dataclass
class TocEntry:
    number: int
    href: str
    when: str
    count: str
    length: str
    bar: float
    recap: bool
    title: str  # the full date and time
    share: float | None  # your part of the messages, in percent
    quiet: str | None  # a long silence before it
    start: int  # minutes on the cover's picture, from its first day
    end: int


@dataclass
class TocMonth:
    name: str
    id: str
    chapters: list[TocEntry] = field(default_factory=list)
    messages: int = 0


@dataclass
class TocYear:
    year: int
    months: list[TocMonth] = field(default_factory=list)


@dataclass
class Tick:
    left: float  # percent
    text: str
    rest: str = ""  # left out on a phone: "J" + "an"


@dataclass
class Band:
    """One strip of the cover's picture: a column for each day, a row for each hour."""

    name: str
    day: int  # its first day, counted from the first day of the picture
    days: int
    levels: list[str]  # SVG paths of the hours with messages, from quiet to busy
    ticks: list[Tick]


@dataclass
class Volume:
    """One part of the book for printing: whole chapters, about PRINT_PAGES pages."""

    number: int  # from 1
    total: int
    file: str
    chapters: list[Chapter]
    span: str  # the dates it covers
    pages: int  # estimated
    years: list[TocYear]  # its contents
    prev: str | None = None
    next: str | None = None


# ── Writing ──────────────────────────────────────────────────────────────────────────────


MARKER = ".telegram-story-book"  # marks a folder this tool writes and may clean up


def write_book(story: Story, settings: Settings,
               out_dir: Path | None = None) -> tuple[Path, list[Path]]:
    """Write the book. Returns its index.html and the pages to print, one per volume."""
    writer = BookWriter(story, settings, out_dir or settings.book_dir)
    return writer.write(), writer.prints


class BookWriter:
    def __init__(self, story: Story, settings: Settings, out_dir: Path) -> None:
        self.story = story
        self.zone = story.zone
        self.out = out_dir
        main = settings.main_export
        self.media_root = (main if main.is_dir() else main.parent).resolve()
        self.title = settings.title
        self.you = settings.your_name
        self.them = settings.main_name or story.main_chat.name or "Main"
        self.by_id = {m.id: m for c in story.chapters for m in c.messages}
        self.side_labels = self._side_labels()
        self.width = max(4, len(str(len(story.chapters))))
        self.first_day = self._first_day()
        self.linked: set[Path] = set()  # media files this build uses
        self.prints: list[Path] = []  # the print volumes written
        self.env = Environment(
            loader=PackageLoader("telegram_story", "templates"),
            autoescape=select_autoescape(default=True),
            trim_blocks=True,
            lstrip_blocks=True,
        )

    def write(self) -> Path:
        self._claim_folder()
        (self.out / "chapters").mkdir(parents=True, exist_ok=True)
        self._copy_assets()
        chapters = self.story.chapters
        total = len(chapters)
        info = self._book_info()
        page = self.env.get_template("chapter.html")
        for i, chapter in enumerate(chapters):
            view = self.chapter_page(chapter)
            if i > 0:
                view.prev = self._link(chapters[i - 1], chapters[i - 1], chapter)
            if i + 1 < total:
                view.next = self._link(chapters[i + 1], chapter, chapters[i + 1])
            html = page.render(ch=view, book=info, root="../")
            (self.out / "chapters" / self._file(chapter)).write_text(html, encoding="utf-8")
        volumes = self._volumes()
        index = self.out / "index.html"
        index.write_text(
            self.env.get_template("index.html").render(book=info, root="", volumes=volumes),
            encoding="utf-8",
        )
        # The book for printing and saving as a PDF, in volumes. Each is streamed to disk
        # chapter by chapter, so a long one never sits in memory as one big string.
        for vol in volumes:
            whole = self.env.get_template("print.html").stream(
                book=info, vol=vol, root="", whole=True,
                chapters=(self.chapter_page(c) for c in vol.chapters))
            whole.dump(str(self.out / vol.file), encoding="utf-8")
        self.prints = [self.out / v.file for v in volumes]
        self._sweep({self._file(c) for c in chapters}, {v.file for v in volumes})
        return index

    def _claim_folder(self) -> None:
        """Write only into a new or empty folder, or one this tool wrote before."""
        out = self.out
        if out.is_dir() and any(out.iterdir()) and not (out / MARKER).is_file():
            raise SettingsError(
                f"{out} already has files in it that telegram-story didn't write. "
                "Choose a new or empty folder for the book (the `out` setting or --out).")
        out.mkdir(parents=True, exist_ok=True)
        (out / MARKER).write_text(
            "Written by telegram-story. Rebuilding the book replaces what is in this folder.\n",
            encoding="utf-8")

    def _sweep(self, pages: set[str], prints: set[str]) -> None:
        """Remove pages and media from an earlier build that this one didn't write.

        They would still hold old messages, though nothing links to them any more.
        """
        for page in (self.out / "chapters").glob("*.html"):
            if page.name not in pages:
                page.unlink()
        for page in self.out.glob("print*.html"):
            if page.name not in prints:
                page.unlink()
        media = self.out / "media"
        if not media.is_dir():
            return
        for path in sorted(media.rglob("*"), reverse=True):  # files before their folders
            if path.is_dir() and not path.is_symlink():
                if not any(path.iterdir()):
                    path.rmdir()
            elif path.resolve() not in self.linked:
                path.unlink()

    # ── Chapter pages ──

    def chapter_page(self, chapter: Chapter) -> ChapterPage:
        s = chapter.stats
        start, end = local(s.start, self.zone), local(s.end, self.zone)
        n = chapter.number
        prev = self.story.chapters[n - 2] if n > 1 else None
        if prev is None:
            silence = "The beginning"
        else:
            silence = f"After {dur(s.start - prev.stats.end)} of silence"

        if end.date() == start.date():
            span = f"{start:%H:%M} – {end:%H:%M}"
        elif (end.date() - start.date()).days == 1:
            span = f"{start:%H:%M} – {end:%H:%M} the next day"
        else:
            span = f"{start:%H:%M} – {short_date(end)}, {end:%H:%M}"
        if s.length >= 60:
            span += f" · {dur(s.length)}"

        figures = self._figures(chapter)
        compact = None
        if s.messages + s.calls <= 3:  # a tiny chapter gets one quiet line instead
            compact = f"{plural(s.messages, 'message')} · {self.you} {s.from_you} · {self.them} {s.from_them}"
            if s.calls:
                compact += f" · {plural(s.calls, 'call')}"

        return ChapterPage(
            number=n,
            title=long_date(start),
            subtitle=span,
            silence=silence,
            day=short_date(start, year=True),
            figures=figures,
            extras=self._extras(chapter),
            compact=compact,
            recap=[self._line(m, True) for m in chapter.recap],
            lead_in=self._side_note(chapter.lead_in),
            items=self._items(chapter),
        )

    def _figures(self, chapter: Chapter) -> list[Figure]:
        s = chapter.stats
        figs = [
            Figure(f"{s.messages:,}", "message" if s.messages == 1 else "messages"),
            Figure(f"{s.from_you:,} · {s.from_them:,}", f"{self.you} · {self.them}",
                   _share(s.from_you, s.from_them)),
        ]
        if s.calls:
            figs.append(Figure(dur(s.call_seconds), f"on the phone · {plural(s.calls, 'call')}"))
        if s.side_messages:
            figs.append(Figure(f"{s.side_messages:,}",
                         f"side messages · {plural(s.side_chats, 'chat')}"))
        if s.longest_reply_them:
            figs.append(Figure(dur(s.longest_reply_them), f"{_possessive(self.them)} slowest reply"))
        if s.longest_reply_you:
            figs.append(Figure(dur(s.longest_reply_you), f"{_possessive(self.you)} slowest reply"))
        if s.busiest_hour is not None and s.messages >= 10:
            figs.append(Figure(f"{s.busiest_hour:02d}:00", "busiest hour"))
        return figs

    def _extras(self, chapter: Chapter) -> str | None:
        s = chapter.stats
        parts = []
        for kind, n in sorted(s.media.items(), key=lambda kv: (-kv[1], kv[0])):
            one, many = _MEDIA_WORDS.get(kind, ("file", "files"))
            parts.append(plural(n, one, many))
        if s.words:
            parts.append(plural(s.words, "word"))
        return " · ".join(parts) or None

    def _items(self, chapter: Chapter) -> list[Line | Divider]:
        items: list[Line | Divider] = []
        prev: Message | None = None
        for moment in chapter.moments:
            m = moment.main
            broke = False
            if prev is not None:
                gap = m.ts - prev.ts
                then, now = local(prev.ts, self.zone), local(m.ts, self.zone)
                if now.date() != then.date():
                    label = long_date(now, year=False)
                    if gap >= GAP_MARK:
                        label += f" · {dur(gap)} later"
                    items.append(Divider(label, "day"))
                    broke = True
                elif gap >= GAP_MARK:
                    items.append(Divider(f"{dur(gap)} later", "gap"))
                    broke = True
            new_speaker = (prev is None or broke or prev.sender != m.sender
                           or m.ts - prev.ts > REGROUP)
            line = self._line(m, new_speaker)
            line.side = self._side_note(moment.meanwhile)
            items.append(line)
            prev = m
        return items

    def _line(self, m: Message, show_speaker: bool) -> Line:
        mine = m.sender == self.story.owner
        name = self.you if mine else self.them
        service = _service_text(m) if m.is_service else None
        reply = None
        if m.reply_to is not None and m.reply_to in self.by_id:
            target = self.by_id[m.reply_to]
            reply = _snippet(target.text) or (_media_label(target.media) if target.media else "")
        return Line(
            time=f"{local(m.ts, self.zone):%H:%M}",
            mine=mine,
            speaker=name if show_speaker else None,
            text=m.text,
            media=self._media(m.media) if m.media else None,
            service=service,
            reply=reply or None,
            forwarded=m.forwarded_from,
            edited=m.edited_ts is not None,
        )

    def _side_note(self, msgs: tuple[Message, ...] | list[Message]) -> SideNote | None:
        if not msgs:
            return None
        runs: list[SideRun] = []
        for s in msgs:
            label, color = self.side_labels[s.chat_id]
            mine = s.sender == self.story.owner
            text = s.text if not s.is_service else _service_text(s)
            media = _media_label(s.media) if s.media else None
            line = SideLine(
                time=f"{local(s.ts, self.zone):%H:%M}",
                mine=mine,
                who=self.you if mine else label,
                text=text,
                media=media if media or text else NOT_IN_EXPORT,
            )
            if runs and runs[-1].chat_id == s.chat_id:
                runs[-1].lines.append(line)
            else:
                runs.append(SideRun(s.chat_id, label, color, [line]))
        return SideNote(runs, len(msgs), len({s.chat_id for s in msgs}), len(msgs) > FOLD_AFTER)

    def _side_labels(self) -> dict[int, tuple[str, int]]:
        """A name and a colour for every side chat, in order of first appearance.

        Deleted accounts have no name, so they're numbered: "Deleted account 1", "… 2".
        """
        labels: dict[int, tuple[str, int]] = {}
        deleted = 0
        for chapter in self.story.chapters:
            for s in chapter.side:
                if s.chat_id in labels:
                    continue
                chat = self.story.side_chats.get(s.chat_id) or Chat(s.chat_id, "personal_chat", None)
                if chat.name:
                    name = chat.name
                else:
                    deleted += 1
                    name = f"Deleted account {deleted}"
                labels[s.chat_id] = (name, len(labels) % SIDE_COLORS)
        return labels

    # ── Media ──

    def _media(self, media: Media) -> MediaView:
        view = MediaView(kind=media.kind, label=_media_label(media), width=media.width,
                         height=media.height, emoji=media.emoji)
        if media.path and media.kind in _SHOWN:
            view.src = self._link_media(media.path)
        if media.thumbnail and media.kind in ("video_message", "video_file"):
            view.poster = self._link_media(media.thumbnail)
        if media.path and media.kind in _SHOWN and view.src is None:
            view.label += " (file missing)"
        return view

    def _link_media(self, rel: str) -> str | None:
        """Hard-link (or copy) one media file into the book. Returns its URL from the book's folder."""
        src = (self.media_root / rel).resolve()
        if not src.is_relative_to(self.media_root) or not src.is_file():
            return None  # outside the export, or not there
        media_dir = (self.out / "media").resolve()
        dst = (media_dir / rel).resolve()
        if not dst.is_relative_to(media_dir):
            return None
        if not (dst.is_file() and dst.stat().st_size == src.stat().st_size):
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.unlink(missing_ok=True)
            try:
                os.link(src, dst)
            except OSError:
                shutil.copy2(src, dst)
        self.linked.add(dst)
        return "media/" + quote(rel)  # from the book's folder: pages add their own way there

    # ── Index ──

    def _book_info(self) -> dict:
        """Cover, overall figures and contents."""
        chapters = self.story.chapters
        stats = [c.stats for c in chapters]
        calls = sum(s.calls for s in stats)
        call_time = sum(s.call_seconds for s in stats)
        side_chats = {m.chat_id for c in chapters for m in c.side}
        days = {local(m.ts, self.zone).date() for c in chapters for m in c.messages}
        yours, theirs = sum(s.from_you for s in stats), sum(s.from_them for s in stats)
        figures = [
            Figure(f"{len(chapters):,}", "chapters"),
            Figure(f"{sum(s.messages for s in stats):,}", "messages"),
            Figure(f"{yours:,} · {theirs:,}", f"{self.you} · {self.them}", _share(yours, theirs)),
            Figure(f"{len(days):,}", "days"),
            Figure(f"{sum(s.words for s in stats):,}", "words"),
        ]
        if calls:
            figures.append(Figure(dur(call_time), f"on the phone · {plural(calls, 'call')}"))
        side_total = sum(s.side_messages for s in stats)
        if side_total:
            figures.append(Figure(f"{side_total:,}",
                                  f"side messages · {plural(len(side_chats), 'chat')}"))
        return {
            "title": self.title,
            "span": self._span(stats[0].start, stats[-1].end),
            "total": len(chapters),
            "figures": figures,
            "years": self._toc(chapters),
            "you": self.you,
            "them": self.them,
            "first": f"chapters/{self._file(chapters[0])}",
            "bands": self._bands(),
            # Room for the names beside the messages, in rem. A longer name is cut short.
            "names": round(min(7.5, max(3, .56 * max(len(self.you), len(self.them)) + .6)), 1),
        }

    def _span(self, start: int, end: int) -> str:
        first, last = local(start, self.zone), local(end, self.zone)
        if first.date() == last.date():
            return long_date(first)
        return f"{short_date(first, year=True)} – {short_date(last, year=True)}"

    def _toc(self, chapters: Sequence[Chapter]) -> list[TocYear]:
        """The contents, by year and month. Bars compare chapter sizes across the whole book."""
        biggest = max((c.stats.messages for c in self.story.chapters), default=0) or 1
        years: list[TocYear] = []
        for c in chapters:
            d = local(c.stats.start, self.zone)
            if not years or years[-1].year != d.year:
                years.append(TocYear(d.year))
            months = years[-1].months
            name = MONTHS[d.month - 1]
            if not months or months[-1].name != name:
                months.append(TocMonth(name, f"m{d.year}-{d.month:02d}"))
            months[-1].messages += c.stats.messages
            quiet = c.stats.start - self.story.chapters[c.number - 2].stats.end if c.number > 1 else 0
            months[-1].chapters.append(TocEntry(
                number=c.number,
                href=f"chapters/{self._file(c)}",
                when=f"{DAYS[d.weekday()]} {d.day}, {d:%H:%M}",
                count=f"{c.stats.messages:,}",
                length=dur(c.stats.length) if c.stats.length >= 60 else "",
                bar=round(100 * c.stats.messages / biggest, 1),
                recap=bool(c.recap),
                title=f"{short_date(d, year=True)}, {d:%H:%M}",
                share=_share(c.stats.from_you, c.stats.from_them),
                quiet=dur(quiet) if quiet >= QUIET_MARK else None,
                start=self._minutes(c.stats.start),
                end=self._minutes(c.stats.end),
            ))
        return years

    # ── The cover's picture: every hour with messages, day by day ──

    def _picture_time(self, ts: int) -> datetime:
        """Local time, moved back so that a day starts at DAY_STARTS."""
        return local(ts, self.zone).replace(tzinfo=None) - timedelta(hours=DAY_STARTS)

    def _first_day(self) -> date:
        """A story of up to a year is one strip. A longer one gets a strip per calendar year."""
        first = self._picture_time(self.story.chapters[0].stats.start).date()
        last = self._picture_time(self.story.chapters[-1].stats.end).date()
        return first if (last - first).days <= 366 else date(first.year, 1, 1)

    def _minutes(self, ts: int) -> int:
        since = self._picture_time(ts) - datetime.combine(self.first_day, datetime.min.time())
        return int(since.total_seconds() // 60)

    def _bands(self) -> list[Band]:
        hours: Counter[tuple[int, int]] = Counter()
        for c in self.story.chapters:
            for m in c.messages:
                day, minute = divmod(self._minutes(m.ts), 24 * 60)
                hours[day, minute // 60] += 1
        # Four levels, split by how busy this chat's own hours are.
        counts = sorted(hours.values())
        cuts = [counts[int(len(counts) * q)] for q in (.4, .7, .9)]

        first = self.first_day
        last = first + timedelta(days=max(day for day, _ in hours))
        if (last - first).days <= 366:
            spans = [(first, last)]
        else:
            spans = [(date(y, 1, 1), date(y, 12, 31)) for y in range(first.year, last.year + 1)]
        bands = []
        for start, end in spans:
            offset, days = (start - first).days, (end - start).days + 1
            levels = [""] * 4
            for (day, hour), n in sorted(hours.items()):
                if offset <= day < offset + days:
                    levels[sum(n > cut for cut in cuts)] += f"M{day - offset}.5 {hour}.1v.8"
            name = str(start.year) if start.year == end.year else f"{start.year}–{end.year}"
            bands.append(Band(name, offset, days, levels, _ticks(start, days)))
        return bands

    # ── Print volumes ──

    def _volumes(self) -> list[Volume]:
        """Split the book for printing into volumes of about PRINT_PAGES pages.

        A browser lays out every page before it shows the print dialog, so one page holding
        thousands of them never opens. Volumes are cut between chapters, and as even as that
        allows. A chapter longer than a volume gets one of its own.
        """
        chapters = self.story.chapters
        sizes = [self._print_pages(self.chapter_page(c)) for c in chapters]
        total = sum(sizes)
        count = max(1, min(len(chapters), math.ceil(total / PRINT_PAGES)))
        groups: list[list[Chapter]] = [[]]
        pages: list[float] = [0.0]
        done = 0.0
        for chapter, size in zip(chapters, sizes):
            # Start the next volume when this chapter's middle passes the next even cut.
            if groups[-1] and done + size / 2 > len(groups) * total / count:
                groups.append([])
                pages.append(0.0)
            groups[-1].append(chapter)
            pages[-1] += size
            done += size
        volumes = []
        for n, (group, size) in enumerate(zip(groups, pages), 1):
            toc = self._toc(group)
            file = "print.html" if len(groups) == 1 else f"print-{n:02d}.html"
            span = self._span(group[0].stats.start, group[-1].stats.end)
            volumes.append(Volume(n, len(groups), file, group, span,
                                  round(_front_pages(toc) + size), toc))
        for a, b in zip(volumes, volumes[1:]):
            a.next, b.prev = b.file, a.file
        return volumes

    def _print_pages(self, ch: ChapterPage) -> float:
        """About how many A5 pages a chapter takes in print. An estimate from the print styles,
        checked against the PDFs Chrome makes of fake books: close, not exact."""
        rem = _PRINT_HEAD_SMALL if ch.compact else _PRINT_HEAD
        if ch.recap:
            rem += 4 + sum(_line_rem(line) for line in ch.recap) * .92
        if ch.lead_in:
            rem += _side_rem(ch.lead_in)
        for item in ch.items:
            rem += _PRINT_DIVIDER if isinstance(item, Divider) else _line_rem(item)
        pages = rem * _PRINT_SLACK / _PRINT_PAGE
        # A chapter starts on a new page, half empty on average. A tiny one follows on.
        return pages if ch.compact else pages + .5

    def _link(self, chapter: Chapter, before: Chapter, after: Chapter) -> ChapterLink:
        """A link to a neighbouring chapter, with the silence between ``before`` and ``after``."""
        s = chapter.stats
        start = local(s.start, self.zone)
        size = plural(s.messages, "message") if s.messages else plural(s.calls, "call")
        return ChapterLink(chapter.number, self._file(chapter), long_date(start),
                           f"{start:%H:%M} · {size}",
                           dur(after.stats.start - before.stats.end))

    def _file(self, chapter: Chapter) -> str:
        return f"{chapter.number:0{self.width}d}.html"

    def _copy_assets(self) -> None:
        assets = files("telegram_story") / "assets"
        dest = self.out / "assets"
        for name in ("book.css", "book.js"):
            dest.mkdir(parents=True, exist_ok=True)
            (dest / name).write_bytes((assets / name).read_bytes())
        (dest / "fonts").mkdir(exist_ok=True)
        for name in ("Literata.woff2", "Literata-Italic.woff2", "OFL.txt"):
            (dest / "fonts" / name).write_bytes((assets / "fonts" / name).read_bytes())


# Media the book shows. Other files (documents and such) are only named, so they aren't
# brought into the book.
_SHOWN = {"photo", "sticker", "voice_message", "audio_file", "video_message", "video_file",
          "animation"}

_MEDIA_WORDS = {
    "photo": ("photo", "photos"),
    "voice_message": ("voice message", "voice messages"),
    "video_message": ("video message", "video messages"),
    "sticker": ("sticker", "stickers"),
    "animation": ("GIF", "GIFs"),
    "video_file": ("video", "videos"),
    "audio_file": ("audio file", "audio files"),
    "file": ("file", "files"),
    "contact": ("contact", "contacts"),
    "location": ("location", "locations"),
    "poll": ("poll", "polls"),
}


def _media_label(media: Media | None) -> str:
    if media is None:
        return ""
    length = f" · {clock(media.duration)}" if media.duration else ""
    return {
        "photo": "📷 Photo",
        "voice_message": f"🎤 Voice message{length}",
        "video_message": f"⏺ Video message{length}",
        "sticker": f"Sticker {media.emoji or ''}".rstrip(),
        "animation": "GIF",
        "video_file": f"🎬 Video{length}",
        "audio_file": f"🎵 Audio{length}",
        "file": "📎 File",
        "contact": "👤 Contact",
        "location": "📍 Location",
        "poll": "📊 Poll",
    }.get(media.kind, media.kind.replace("_", " ").capitalize())


# Print sizes in rem, from book.css. An A5 page less its margins is 122 × 180 mm, and the
# print text is 9.5pt, so a page holds about 53.7rem of height. Text wraps at about this many
# characters (Cyrillic and Latin are close enough). The slack covers space left at the foot of
# pages when a message or picture doesn't fit and moves to the next one.
_PRINT_PAGE = 53.7
_PRINT_SLACK = 1.03
_CHARS_MAIN = 60
_CHARS_SIDE = 80
_PRINT_HEAD = 20.0  # chapter title and figures
_PRINT_HEAD_SMALL = 11.0  # a tiny chapter's title and one-line summary
_PRINT_DIVIDER = 4.4
_TEXT_WIDTH = 32.0


def _text_lines(text: str, per_line: int) -> int:
    return sum(max(1, math.ceil(len(p) / per_line)) for p in text.split("\n")) if text else 0


def _line_rem(line: Line) -> float:
    """The printed height of one main-chat message, with its side note."""
    rem = .5 + _text_lines(line.text, _CHARS_MAIN) * 1.62
    if line.speaker:
        rem += 2.3
    if line.reply:
        rem += 1.45
    if line.forwarded:
        rem += 1.45
    if line.service:
        rem += 1.26
    if line.media:
        rem += _media_rem(line.media)
    if line.side:
        rem += _side_rem(line.side)
    return rem


def _media_rem(m: MediaView) -> float:
    def scaled(width: float, most: float) -> float:
        return min(most, width * m.height / m.width) if m.width and m.height else most

    if not m.src:
        return 1.5  # a placeholder line
    if m.kind == "photo":
        return scaled(_TEXT_WIDTH, 16) + .8
    if m.kind == "sticker":
        return 4.1 if m.src.endswith((".webm", ".tgs")) else scaled(9, 9) + .4
    if m.kind == "video_message":
        return (8 if m.poster else 0) + 2.1
    if m.kind == "video_file":
        return (scaled(_TEXT_WIDTH, 16) if m.poster else 0) + 2.1
    return 2.1  # sound, a GIF: a caption or placeholder in print


def _front_pages(toc: list[TocYear]) -> int:
    """The cover page, then the contents."""
    rem = 2 + sum(4.5 + sum(2.5 + 1.95 * len(m.chapters) for m in y.months) for y in toc)
    return 1 + math.ceil(rem / _PRINT_PAGE)


def _side_rem(note: SideNote) -> float:
    rem = 2.2 if note.folded else .8  # a long note opens with a "Meanwhile" line in print
    for run in note.runs:
        rem += 1.6 + sum(_text_lines(f"00:00 {line.who}: {line.text} {line.media or ''}",
                                     _CHARS_SIDE) * 1.1 for line in run.lines)
    return rem


def _service_text(m: Message) -> str:
    if m.action == "phone_call":
        return f"📞 Call · {dur(m.call_duration)}" if m.call_duration else "📞 Missed call"
    return SERVICE_TEXT.get(m.action or "", (m.action or "event").replace("_", " "))


def _share(yours: int, theirs: int) -> float | None:
    return round(100 * yours / (yours + theirs), 1) if yours + theirs else None


def _ticks(start: date, days: int) -> list[Tick]:
    """Dates under a strip of the cover's picture: some days for a short one, else the months."""
    if days <= 62:
        return [Tick(round(100 * d / days, 2), f"{day.day} {MONTHS[day.month - 1][:3]}")
                for d in range(0, days, math.ceil(days / 7))
                for day in [start + timedelta(days=d)]]
    ticks = []
    for d in range(days):
        day = start + timedelta(days=d)
        if day.day == 1:
            name = MONTHS[day.month - 1]
            ticks.append(Tick(round(100 * d / days, 2), name[0], name[1:3]))
    return ticks


def _possessive(name: str) -> str:
    return "your" if name.strip().lower() == "you" else f"{name}'s"


def _snippet(text: str, limit: int = 90) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"
