"""Write a Story as a local website styled like a book.

The output folder holds ``index.html`` (cover and contents), one page per chapter in
``chapters/``, the stylesheet, script and fonts in ``assets/``, and the main chat's media in
``media/``. Media files are hard-linked from the export when possible (no extra disk space),
otherwise copied. Nothing in the book loads anything from the internet: a Content Security
Policy in every page blocks it.

All layout decisions are made here, in plain Python. The templates only display them.
"""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from importlib.resources import files
from pathlib import Path
from urllib.parse import quote

from jinja2 import Environment, PackageLoader, select_autoescape

from .fmt import DAYS, MONTHS, clock, dur, local, long_date, plural, short_date
from .model import Chat, Media, Message
from .settings import Settings, SettingsError
from .story import Chapter, Story

FOLD_AFTER = 6  # a "meanwhile" with more side messages than this folds up
GAP_MARK = 60 * 60  # a pause this long inside a chapter gets a "… later" line
REGROUP = 10 * 60  # repeat the speaker's name after a pause this long
SIDE_COLORS = 8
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
class ChapterLink:
    number: int
    href: str
    title: str


@dataclass
class ChapterPage:
    number: int
    title: str
    subtitle: str
    silence: str
    figures: list[tuple[str, str]]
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


@dataclass
class TocMonth:
    name: str
    chapters: list[TocEntry] = field(default_factory=list)


@dataclass
class TocYear:
    year: int
    months: list[TocMonth] = field(default_factory=list)


# ── Writing ──────────────────────────────────────────────────────────────────────────────


MARKER = ".telegram-story-book"  # marks a folder this tool writes and may clean up


def write_book(story: Story, settings: Settings, out_dir: Path | None = None) -> Path:
    """Write the book and return the path of its index.html."""
    return BookWriter(story, settings, out_dir or settings.book_dir).write()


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
        self.linked: set[Path] = set()  # media files this build uses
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
                view.prev = self._link(chapters[i - 1], "")
            if i + 1 < total:
                view.next = self._link(chapters[i + 1], "")
            html = page.render(ch=view, book=info, root="../")
            (self.out / "chapters" / self._file(chapter)).write_text(html, encoding="utf-8")
        index = self.out / "index.html"
        index.write_text(
            self.env.get_template("index.html").render(book=info, root=""),
            encoding="utf-8",
        )
        # The whole book on one page, for printing and saving as a PDF. It's streamed to disk
        # chapter by chapter, so a long book never sits in memory as one big string.
        whole = self.env.get_template("print.html").stream(
            book=info, root="", whole=True, chapters=(self.chapter_page(c) for c in chapters))
        whole.dump(str(self.out / "print.html"), encoding="utf-8")
        self._sweep({self._file(c) for c in chapters})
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

    def _sweep(self, pages: set[str]) -> None:
        """Remove chapter pages and media from an earlier build that this one didn't write.

        They would still hold old messages, though nothing links to them any more.
        """
        for page in (self.out / "chapters").glob("*.html"):
            if page.name not in pages:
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
            figures=figures,
            extras=self._extras(chapter),
            compact=compact,
            recap=[self._line(m, True) for m in chapter.recap],
            lead_in=self._side_note(chapter.lead_in),
            items=self._items(chapter),
        )

    def _figures(self, chapter: Chapter) -> list[tuple[str, str]]:
        """The chapter's opening figures: (value, label) pairs."""
        s = chapter.stats
        figs = [
            (f"{s.messages:,}", "message" if s.messages == 1 else "messages"),
            (f"{s.from_you:,} · {s.from_them:,}", f"{self.you} · {self.them}"),
        ]
        if s.calls:
            figs.append((dur(s.call_seconds), f"on the phone · {plural(s.calls, 'call')}"))
        if s.side_messages:
            figs.append((f"{s.side_messages:,}",
                         f"side messages · {plural(s.side_chats, 'chat')}"))
        if s.longest_reply_them:
            figs.append((dur(s.longest_reply_them), f"{_possessive(self.them)} slowest reply"))
        if s.longest_reply_you:
            figs.append((dur(s.longest_reply_you), f"{_possessive(self.you)} slowest reply"))
        if s.busiest_hour is not None and s.messages >= 10:
            figs.append((f"{s.busiest_hour:02d}:00", "busiest hour"))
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
        first, last = local(stats[0].start, self.zone), local(stats[-1].end, self.zone)
        if first.date() == last.date():
            span = long_date(first)
        else:
            span = f"{short_date(first, year=True)} – {short_date(last, year=True)}"
        biggest = max((c.stats.messages for c in chapters), default=0) or 1
        years: list[TocYear] = []
        for c in chapters:
            d = local(c.stats.start, self.zone)
            if not years or years[-1].year != d.year:
                years.append(TocYear(d.year))
            months = years[-1].months
            name = MONTHS[d.month - 1]
            if not months or months[-1].name != name:
                months.append(TocMonth(name))
            months[-1].chapters.append(TocEntry(
                number=c.number,
                href=f"chapters/{self._file(c)}",
                when=f"{DAYS[d.weekday()]} {d.day}, {d:%H:%M}",
                count=f"{c.stats.messages:,}",
                length=dur(c.stats.length) if c.stats.length >= 60 else "",
                bar=round(100 * c.stats.messages / biggest, 1),
                recap=bool(c.recap),
            ))
        calls = sum(s.calls for s in stats)
        call_time = sum(s.call_seconds for s in stats)
        side_chats = {m.chat_id for c in chapters for m in c.side}
        days = {local(m.ts, self.zone).date() for c in chapters for m in c.messages}
        figures = [
            (f"{len(chapters):,}", "chapters"),
            (f"{sum(s.messages for s in stats):,}", "messages"),
            (f"{sum(s.from_you for s in stats):,} · {sum(s.from_them for s in stats):,}",
             f"{self.you} · {self.them}"),
            (f"{len(days):,}", "days"),
            (f"{sum(s.words for s in stats):,}", "words"),
        ]
        if calls:
            figures.append((dur(call_time), f"on the phone · {plural(calls, 'call')}"))
        side_total = sum(s.side_messages for s in stats)
        if side_total:
            figures.append((f"{side_total:,}", f"side messages · {plural(len(side_chats), 'chat')}"))
        return {
            "title": self.title,
            "span": span,
            "total": len(chapters),
            "figures": figures,
            "years": years,
            "you": self.you,
            "them": self.them,
        }

    def _link(self, chapter: Chapter, prefix: str) -> ChapterLink:
        start = local(chapter.stats.start, self.zone)
        return ChapterLink(chapter.number, prefix + self._file(chapter),
                           f"{short_date(start, year=True)}, {start:%H:%M}")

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


def _service_text(m: Message) -> str:
    if m.action == "phone_call":
        return f"📞 Call · {dur(m.call_duration)}" if m.call_duration else "📞 Missed call"
    return SERVICE_TEXT.get(m.action or "", (m.action or "event").replace("_", " "))


def _possessive(name: str) -> str:
    return "your" if name.strip().lower() == "you" else f"{name}'s"


def _snippet(text: str, limit: int = 90) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"
