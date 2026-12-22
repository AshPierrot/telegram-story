"""Command line: ``telegram-story <command>``."""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from collections.abc import Collection
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .model import Chat
from .reader import FULL, SINGLE_CHAT, ExportFormatError, ExportReader
from .settings import SettingsError
from .story import StoryError

INSPECT_HEADER = """\
telegram-story inspect: counts and field names only. No names, IDs or message text,
so this output is safe to share when asking for help."""


@dataclass
class Summary:
    """Content-free facts about one export."""

    reader: ExportReader
    has_owner: bool = False
    chats: Counter[str] = field(default_factory=Counter)
    deleted_personal_chats: int = 0
    senders: Counter[str] = field(default_factory=Counter)  # personal chats: you, them, unclear
    messages: int = 0
    service: int = 0
    first_ts: int | None = None
    last_ts: int | None = None
    media: Counter[str] = field(default_factory=Counter)
    files_found: int = 0
    files_missing: int = 0
    skipped: Counter[str] = field(default_factory=Counter)
    single_chat: Chat | None = None
    # chat id -> {message id: timestamp}, for the chats being cross-checked
    tracked: dict[int, dict[int, int]] = field(default_factory=dict)


def summarize(reader: ExportReader, track: Collection[int] = ()) -> Summary:
    """Read one export. Message IDs and times are kept for chats in ``track`` and for a
    single-chat export's chat, for the cross-check."""
    s = Summary(reader)
    owner = None
    if reader.kind == FULL:
        user_id = reader.owner_id()
        s.has_owner = user_id is not None
        owner = f"user{user_id}" if user_id is not None else None
    current: Chat | None = None
    for item in reader.items():
        if isinstance(item, Chat):
            current = item
            s.chats[item.type] += 1
            if item.type == "personal_chat" and item.name is None:
                s.deleted_personal_chats += 1
            if reader.kind == SINGLE_CHAT:
                s.single_chat = item
            if item.id in track or reader.kind == SINGLE_CHAT:
                s.tracked[item.id] = {}
            continue
        msg = item
        s.messages += 1
        s.service += msg.is_service
        s.first_ts = msg.ts if s.first_ts is None else min(s.first_ts, msg.ts)
        s.last_ts = msg.ts if s.last_ts is None else max(s.last_ts, msg.ts)
        if msg.media is not None:
            s.media[msg.media.kind] += 1
            if msg.media.path is not None:
                if (reader.folder / msg.media.path).is_file():
                    s.files_found += 1
                else:
                    s.files_missing += 1
            elif msg.media.skipped is not None:
                s.skipped[msg.media.skipped] += 1
        if current is not None and current.id in s.tracked:
            s.tracked[current.id][msg.id] = msg.ts
        if owner and current is not None and current.type == "personal_chat" \
                and not msg.is_service:
            if msg.sender == owner:
                s.senders["you"] += 1
            elif msg.sender == f"user{current.id}":
                s.senders["them"] += 1
            else:
                s.senders["unclear"] += 1
    return s


def cmd_inspect(paths: list[str]) -> int:
    readers = [ExportReader(p, progress=True) for p in paths]
    print(INSPECT_HEADER)

    # Read single-chat exports first (they're small) so the full export can be checked
    # against them in one pass.
    summaries: dict[int, Summary] = {}
    for i, r in enumerate(readers):
        if r.kind == SINGLE_CHAT:
            summaries[i] = summarize(r)
    singles = [s for s in summaries.values() if s.single_chat is not None]
    track = {s.single_chat.id for s in singles if s.single_chat is not None}
    for i, r in enumerate(readers):
        if r.kind == FULL:
            summaries[i] = summarize(r, track)

    for i in range(len(paths)):
        _print_summary(i + 1, summaries[i])

    fulls = [s for s in summaries.values() if s.reader.kind == FULL]
    if singles and fulls:
        print("\nCross-check")
        for single in singles:
            assert single.single_chat is not None
            _print_cross_check(single, fulls)
    return 0


def _print_summary(n: int, s: Summary) -> None:
    r = s.reader
    print(f"\n[{n}] {r.folder.name}")  # folder name only: a full path can contain a username
    if r.kind == FULL:
        _row("kind", f"full export, {_size(r.size)}")
        _row("account info", "found" if s.has_owner else
             "MISSING: export again with \"Account information\" ticked")
    else:
        chat_type = s.single_chat.type if s.single_chat else "unknown"
        _row("kind", f"single chat ({chat_type}), {_size(r.size)}")
    if r.kind == FULL:
        _row("chats", _counts(s.chats) or "none")
        _row("deleted accounts", f"{s.deleted_personal_chats:,} of the personal chats")
    _row("messages", f"{s.messages:,} (calls and other service messages: {s.service:,})")
    if s.first_ts is not None and s.last_ts is not None:
        first, last = _year(s.first_ts), _year(s.last_ts)
        _row("years", str(first) if first == last else f"{first}–{last}")
    _row("media", _counts(s.media) or "none")
    files = [f"{s.files_found:,} in the export"]
    if s.files_missing:
        files.append(f"{s.files_missing:,} MISSING on disk")
    files += [f"{v:,} {k.replace('_', ' ')}" for k, v in s.skipped.most_common()]
    _row("media files", ", ".join(files))
    if s.senders:
        _row("personal chats", f"from you {s.senders['you']:,} · from them "
             f"{s.senders['them']:,} · sender unclear {s.senders['unclear']:,}")
    blank = f"{r.blank_messages:,} with no text or media"
    if r.blank_fields:
        blank += f"; their fields: {_counts(r.blank_fields)}"
    _row("empty messages", blank if r.blank_messages else "none")
    _row("problems", _counts(r.problems) or "none")
    _row("unused fields", _counts(r.unknown_keys) or "none")


def _print_cross_check(single: Summary, fulls: list[Summary]) -> None:
    assert single.single_chat is not None
    chat_id = single.single_chat.id
    mine = single.tracked[chat_id]
    for full in fulls:
        theirs = full.tracked.get(chat_id)
        if theirs is None:
            _row("main chat", "NOT FOUND in the full export. Is it the same account?")
            continue
        both = mine.keys() & theirs.keys()
        same_time = sum(1 for k in both if mine[k] == theirs[k])
        _row("main chat", "found in the full export")
        _row("same messages", f"{same_time:,} of {len(mine):,} match (same ID and time)")
        if len(mine) - len(both):
            _row("only in single", f"{len(mine) - len(both):,}")
        if len(theirs) - len(both):
            _row("only in full", f"{len(theirs) - len(both):,}")
        if len(both) - same_time:
            _row("time differs", f"{len(both) - same_time:,}")


def _row(label: str, value: str) -> None:
    print(f"    {label + ':':<19}{value}")


def _counts(c: Counter[str]) -> str:
    return " · ".join(f"{k} {v:,}" for k, v in c.most_common())


def _year(ts: int) -> int:
    return datetime.fromtimestamp(ts, timezone.utc).year


def _size(n: int) -> str:
    size = float(n)
    for unit in ("bytes", "KB", "MB"):
        if size < 1024:
            return f"{size:,.0f} {unit}" if unit == "bytes" else f"{size:,.1f} {unit}"
        size /= 1024
    return f"{size:,.1f} GB"


def cmd_outline(settings_path: str) -> int:
    from .outline import render_outline
    from .settings import load_settings
    from .story import build_story

    story = build_story(load_settings(settings_path), progress=True)
    print(render_outline(story), end="")
    return 0


def cmd_book(settings_path: str, out: str | None) -> int:
    from .book import write_book
    from .settings import load_settings
    from .story import build_story

    settings = load_settings(settings_path)
    story = build_story(settings, progress=True)
    index, prints = write_book(story, settings, Path(out) if out else None)
    print(f"Your book is ready: {len(story.chapters):,} chapters. "
          f"Times are in {settings.zone.key}.\n"
          f"Open this file in your browser: {index}")
    if len(prints) == 1:
        print(f"To save it as a PDF, print {prints[0]} from your browser.")
    else:
        print(f"To save it as a PDF, print each of its {len(prints)} volumes from your browser, "
              f"{prints[0].name} to {prints[-1].name}. The contents page links to them.")
    return 0


def cmd_make_fake(out: str, filler: int, seed: int) -> int:
    from .fake import make_fake_exports

    make_fake_exports(Path(out), filler=filler, seed=seed)
    print(f"Fake exports written to {out}/full_export and {out}/main_export.\n"
          f"Try: uv run telegram-story outline --settings {out}/story.toml")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="telegram-story",
        description="Turn one Telegram chat into a book. Runs locally on your Telegram "
        "Desktop export.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser(
        "inspect",
        help="check exports and print counts only (safe to share)",
        description="Read one or more exports and print a summary with counts and field "
        "names only. Give the full export and the main chat's export to check that they fit "
        "together.",
    )
    p.add_argument("exports", nargs="+", help="export folder or its result.json")

    p = sub.add_parser(
        "outline",
        help="preview the chapters: dates and counts only",
        description="Split the main chat into chapters using your settings file and print "
        "when each chapter happened and how big it is. No names, IDs or message text.",
    )
    p.add_argument("--settings", default="story.toml",
                   help="settings file (default: story.toml)")

    p = sub.add_parser(
        "book",
        help="write the book: a local website you open in your browser",
        description="Build the book from your exports and settings. It's written to the "
        "folder set in your settings file (output/book by default).",
    )
    p.add_argument("--settings", default="story.toml",
                   help="settings file (default: story.toml)")
    p.add_argument("--out", help="write the book here instead of the folder in the settings")

    p = sub.add_parser("make-fake", help="write fake exports for development and tests")
    p.add_argument("out", help="folder to write full_export/ and main_export/ into")
    p.add_argument("--filler", type=int, default=0,
                   help="extra random messages, to test a large export (default 0)")
    p.add_argument("--seed", type=int, default=2016)

    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    try:
        if args.command == "inspect":
            return cmd_inspect(args.exports)
        if args.command == "outline":
            return cmd_outline(args.settings)
        if args.command == "book":
            return cmd_book(args.settings, args.out)
        if args.command == "make-fake":
            return cmd_make_fake(args.out, args.filler, args.seed)
    except (ExportFormatError, OSError, SettingsError, StoryError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nstopped", file=sys.stderr)
        return 130
    return 2


if __name__ == "__main__":
    sys.exit(main())
