"""Plain data types the rest of the tool works with, independent of the export format."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Chat:
    id: int
    type: str  # personal_chat, bot_chat, private_group, saved_messages, ...
    name: str | None  # None for deleted accounts


@dataclass(frozen=True, slots=True)
class Media:
    kind: str  # photo, sticker, voice_message, video_message, animation, video_file,
    #            audio_file, file, contact, location, poll, unsupported
    path: str | None  # relative to the export folder; None when the file isn't in the export
    skipped: str | None = None  # not_included, too_big, unavailable, unknown
    duration: int | None = None  # seconds, for voice/video
    emoji: str | None = None  # for stickers
    width: int | None = None
    height: int | None = None
    thumbnail: str | None = None  # preview image for videos and stickers, if exported


@dataclass(frozen=True, slots=True)
class Message:
    chat_id: int
    id: int
    ts: int  # when it was sent, UTC unix time
    sender: str | None  # peer id string, e.g. "user123", even where the export has a bare number
    sender_name: str | None  # None for deleted accounts
    text: str  # formatting flattened to plain text
    is_service: bool = False  # calls, pins, group changes...
    action: str | None = None  # for service messages, e.g. "phone_call"
    call_duration: int | None = None  # seconds, for phone_call
    edited_ts: int | None = None
    reply_to: int | None = None
    forwarded_from: str | None = None
    media: Media | None = None
