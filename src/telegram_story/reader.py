"""Streaming reader for Telegram Desktop JSON exports.

Reads both kinds of export:
- the full export (Settings → Advanced → Export Telegram data), where chats sit under
  ``chats.list``, and
- a single-chat export (chat → ⋮ → Export chat history), where the chat is the root object.

``result.json`` can be gigabytes, so it's parsed as a stream: memory stays flat whatever the
file size. Format details follow Telegram Desktop's own writer (export_output_json.cpp).
"""

from __future__ import annotations

import os
import sys
import time
from collections import Counter
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, BinaryIO

import ijson
from ijson.common import ObjectBuilder

from .model import Chat, Media, Message

FULL = "full"
SINGLE_CHAT = "single_chat"

_SCALAR_EVENTS = frozenset({"string", "number", "null", "boolean"})
_FULL_EXPORT_KEYS = frozenset(
    {"about", "personal_information", "profile_pictures", "stories", "contacts",
     "frequent_contacts", "sessions", "web_sessions", "other_data", "chats", "left_chats"}
)
_CHAT_KEYS = frozenset({"name", "type", "id", "messages"})

# Keys Telegram Desktop writes on regular messages. Anything else gets counted in
# ``unknown_keys``: key names only, so a format change shows up without reading any content.
KNOWN_MESSAGE_KEYS = frozenset(
    {"id", "type", "date", "date_unixtime", "edited", "edited_unixtime", "from", "from_id",
     "author", "forwarded_from", "forwarded_from_id", "saved_from", "reply_to_message_id",
     "reply_to_peer_id", "via_bot", "via_business_bot", "photo", "photo_file_size", "width",
     "height", "media_spoiler", "self_destruct_period_seconds", "file", "file_name",
     "file_size", "thumbnail", "thumbnail_file_size", "media_type", "sticker_emoji",
     "performer", "title", "mime_type", "duration_seconds", "contact_information",
     "contact_vcard", "contact_vcard_file_size", "location_information",
     "live_location_period_seconds", "place_name", "address", "poll", "text",
     "text_entities", "inline_bot_buttons", "reactions", "rich_message", "file_skip_reason",
     "thumbnail_skip_reason", "game_title", "game_description", "game_link",
     "game_message_id", "invoice_information", "todo_list", "paid_stars_amount"}
)
# Fields every message has. The rest say what kind of message it is.
_BASIC_KEYS = frozenset(
    {"id", "type", "date", "date_unixtime", "from", "from_id", "text", "text_entities"}
)


class ExportFormatError(Exception):
    """The file isn't a Telegram Desktop JSON export this tool can read."""


class ExportReader:
    """Reads one export. Create one per file; iterate with ``items()``."""

    def __init__(self, path: str | os.PathLike[str], progress: bool = False) -> None:
        """``progress`` shows a one-line percentage on stderr while reading a big file."""
        self.file = _resolve(Path(path))
        self.folder = self.file.parent
        self.size = self.file.stat().st_size
        self.kind = _detect_kind(self.file)
        # Content-free counters filled while reading. Safe to print and share.
        self.problems: Counter[str] = Counter()
        self.unknown_keys: Counter[str] = Counter()
        # Messages with no text and nothing this reader recognises as media, and the field
        # names they do have: how a format we don't fully read yet shows up.
        self.blank_messages = 0
        self.blank_fields: Counter[str] = Counter()
        self.bytes_read = 0
        self._progress = progress and self.size > 20 * 1024 * 1024 and sys.stderr.isatty()
        self._last_tick = 0.0

    def owner_id(self) -> int | None:
        """The exporting account's user ID, if "Account information" was exported."""
        if self.kind != FULL:
            return None
        with self.file.open("rb") as f:
            try:
                for prefix, event, value in ijson.parse(f):
                    if prefix == "personal_information.user_id":
                        return int(value)
                    if prefix == "" and event == "map_key" and value == "chats":
                        return None  # personal_information is written before chats
            except ijson.JSONError as e:
                raise ExportFormatError(f"{self.file} is not valid JSON: {e}") from e
        return None

    def items(self, want: Callable[[Chat], bool] | None = None) -> Iterator[Chat | Message]:
        """Yield every chat, each followed by its messages, in file order.

        If ``want(chat)`` is False, that chat's messages are skipped without being built.
        """
        p = "chats.list.item." if self.kind == FULL else ""
        chat_prefix = p[:-1]  # "chats.list.item" or "" (the root object)
        meta_keys = {p + "name": "name", p + "type": "type", p + "id": "id"}
        messages_key = p + "messages"
        message_prefix = p + "messages.item"

        meta: dict[str, Any] = {}
        chat: Chat | None = None
        keep = False
        builder: ObjectBuilder | None = None
        seen = 0
        self.bytes_read = 0

        with self.file.open("rb") as raw:
            f = _CountingReader(raw, self)
            try:
                for prefix, event, value in ijson.parse(f):
                    if builder is not None:  # inside a message: the hot path
                        builder.event(event, value)
                        if event == "end_map" and prefix == message_prefix:
                            assert chat is not None
                            msg = self._message(chat.id, builder.value)
                            builder = None
                            if msg is not None:
                                yield msg
                        continue
                    if prefix == message_prefix and event == "start_map":
                        seen += 1
                        if self._progress and seen % 5000 == 0:
                            self._tick()
                        if keep:
                            builder = ObjectBuilder()
                            builder.event(event, value)
                        continue
                    if prefix in meta_keys and event in _SCALAR_EVENTS:
                        meta[meta_keys[prefix]] = value
                    elif prefix == messages_key and event == "start_array":
                        chat = self._chat(meta)
                        yield chat
                        keep = want is None or want(chat)
                    elif prefix == chat_prefix and event == "start_map":
                        meta, chat, keep = {}, None, False
                    elif prefix == chat_prefix and event == "end_map":
                        if chat is None and "id" in meta:  # a chat with no messages key
                            yield self._chat(meta)
                        meta, chat, keep = {}, None, False
            except ijson.IncompleteJSONError as e:
                raise ExportFormatError(
                    f"{self.file} ends too early. Did the export finish? ({e})"
                ) from e
            except ijson.JSONError as e:
                raise ExportFormatError(f"{self.file} is not valid JSON: {e}") from e
            finally:
                if self._progress:
                    print("\r" + " " * 60 + "\r", end="", file=sys.stderr, flush=True)

    def _tick(self) -> None:
        now = time.monotonic()
        if now - self._last_tick < 0.5:
            return
        self._last_tick = now
        pct = 100 * self.bytes_read / max(self.size, 1)
        print(f"\r  reading {self.folder.name}: {pct:3.0f}%", end="", file=sys.stderr, flush=True)

    def _chat(self, meta: dict[str, Any]) -> Chat:
        if not isinstance(meta.get("id"), int):
            raise ExportFormatError(
                f"{self.file}: found a chat without an ID before its messages. "
                "This export's layout isn't supported yet."
            )
        name = meta.get("name")
        if name in ("", "Deleted Account"):
            name = None
        return Chat(id=meta["id"], type=meta.get("type") or "unknown", name=name)

    def _message(self, chat_id: int, d: dict[str, Any]) -> Message | None:
        mtype = d.get("type")
        if mtype == "unsupported":
            self.problems["unsupported message (skipped)"] += 1
            return None
        mid = d.get("id")
        if not isinstance(mid, int):
            self.problems["message without an ID (skipped)"] += 1
            return None
        ts = _unix(d.get("date_unixtime"))
        if ts is None:
            # The readable "date" is in the exporting computer's time zone, so it can't be
            # trusted. Refuse to guess.
            self.problems["message without date_unixtime (skipped)"] += 1
            return None

        is_service = mtype == "service"
        if not is_service:
            for key in d.keys() - KNOWN_MESSAGE_KEYS:
                self.unknown_keys[key] += 1

        sender_name = d.get("actor" if is_service else "from")
        action = d.get("action") if is_service else None
        text = _flatten(d.get("text"))
        media = None if is_service else _media(d)
        if not is_service and not text and media is None:
            self.blank_messages += 1
            self.blank_fields.update(d.keys() - _BASIC_KEYS or ["(none)"])
        return Message(
            chat_id=chat_id,
            id=mid,
            ts=ts,
            sender=_peer(d.get("actor_id" if is_service else "from_id")),
            sender_name=sender_name if isinstance(sender_name, str) and sender_name else None,
            text=text,
            is_service=is_service,
            action=action if isinstance(action, str) else None,
            call_duration=_int(d.get("duration_seconds")) if action == "phone_call" else None,
            edited_ts=_unix(d.get("edited_unixtime")),
            reply_to=_reply_to(d, chat_id),
            forwarded_from=_str(d.get("forwarded_from")),
            media=media,
        )


class _CountingReader:
    """File wrapper that records how far the parser has read, for progress display."""

    def __init__(self, raw: BinaryIO, reader: ExportReader) -> None:
        self._raw = raw
        self._reader = reader

    def read(self, size: int = -1) -> bytes:
        chunk = self._raw.read(size)
        self._reader.bytes_read += len(chunk)
        return chunk


def _resolve(path: Path) -> Path:
    if path.is_dir():
        path = path / "result.json"
    if not path.is_file():
        raise FileNotFoundError(
            f"No export found at {path}. Give the export folder or its result.json."
        )
    return path


def _detect_kind(file: Path) -> str:
    with file.open("rb") as f:
        try:
            for prefix, event, value in ijson.parse(f):
                if prefix == "" and event == "start_map":
                    continue
                if prefix == "" and event == "map_key":
                    if value in _FULL_EXPORT_KEYS:
                        return FULL
                    if value in _CHAT_KEYS:
                        return SINGLE_CHAT
                    raise ExportFormatError(
                        f"{file} doesn't look like a Telegram Desktop export "
                        f"(it starts with the key {value!r})."
                    )
                break
        except ijson.JSONError as e:
            raise ExportFormatError(f"{file} is not valid JSON: {e}") from e
    raise ExportFormatError(
        f"{file} doesn't look like a Telegram Desktop JSON export. "
        "Was it exported as HTML? This tool needs the JSON format."
    )


def _flatten(text: Any) -> str:
    """Telegram writes plain text as a string, formatted text as a list of pieces."""
    if isinstance(text, str):
        return text
    if isinstance(text, list):
        return "".join(
            part if isinstance(part, str) else str(part.get("text", ""))
            for part in text
            if isinstance(part, (str, dict))
        )
    return ""


def _media(d: dict[str, Any]) -> Media | None:
    if "photo" in d:
        kind, ref = "photo", d["photo"]
    elif "file" in d:
        kind, ref = _str(d.get("media_type")) or "file", d["file"]
    elif "contact_information" in d:
        return Media(kind="contact", path=None)
    elif "location_information" in d:
        return Media(kind="location", path=None)
    elif "poll" in d:
        return Media(kind="poll", path=None)
    else:
        return None

    path, skipped = _file_ref(ref)
    if skipped is None and isinstance(d.get("file_skip_reason"), str):
        path, skipped = None, d["file_skip_reason"]
    return Media(
        kind=kind,
        path=path,
        skipped=skipped,
        duration=_int(d.get("duration_seconds")),
        emoji=_str(d.get("sticker_emoji")),
        width=_int(d.get("width")),
        height=_int(d.get("height")),
        thumbnail=_file_ref(d["thumbnail"])[0] if "thumbnail" in d else None,
    )


def _file_ref(ref: Any) -> tuple[str | None, str | None]:
    """A media path, or the reason it's missing.

    When a file isn't exported, Telegram Desktop writes a note in brackets where the path would
    be, e.g. "(File not included. Change data exporting settings to download.)".
    """
    if not isinstance(ref, str) or not ref:
        return None, "unknown"
    if ref.startswith("(") and ref.endswith(")"):
        note = ref.lower()
        if "not included" in note:
            return None, "not_included"
        if "exceeds maximum size" in note:
            return None, "too_big"
        if "unavailable" in note:
            return None, "unavailable"
        return None, "unknown"
    return ref, None


def _unix(value: Any) -> int | None:
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.isdigit():
        return int(value)
    return None


def _int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _peer(value: Any) -> str | None:
    """Who sent a message, as Telegram Desktop writes it today: "user123".

    Older exports write a user's ID as a bare number instead.
    """
    if isinstance(value, str) and value:
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        return f"user{value}"
    return None


def _reply_to(d: dict, chat_id: int) -> int | None:
    """The ID of the message this one replies to, if that message is in the same chat.

    A reply to a message in another chat or channel carries reply_to_peer_id. Its message ID
    comes from that chat's own numbering, so it means nothing here.
    """
    reply = _int(d.get("reply_to_message_id"))
    peer = d.get("reply_to_peer_id")
    if reply is None or peer is None:
        return reply
    digits = str(peer).removeprefix("user")
    return reply if digits.isdigit() and int(digits) == chat_id else None


def _str(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None
