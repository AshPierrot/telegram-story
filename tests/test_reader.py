import json
from pathlib import Path

import pytest

from telegram_story import fake
from telegram_story.model import Chat, Message
from telegram_story.reader import FULL, SINGLE_CHAT, ExportFormatError, ExportReader

FIXTURES = Path(__file__).parent.parent / "fixtures"
FULL_EXPORT = FIXTURES / "full_export"
MAIN_EXPORT = FIXTURES / "main_export"


def read_all(path, want=None) -> tuple[dict[int, Chat], dict[int, list[Message]]]:
    chats: dict[int, Chat] = {}
    messages: dict[int, list[Message]] = {}
    current = None
    for item in ExportReader(path).items(want):
        if isinstance(item, Chat):
            current = item
            chats[item.id] = item
            messages[item.id] = []
        else:
            assert current is not None and item.chat_id == current.id
            messages[item.chat_id].append(item)
    return chats, messages


def by_text(msgs: list[Message], text: str) -> Message:
    [m] = [m for m in msgs if m.text == text]
    return m


def test_detects_export_kind():
    assert ExportReader(FULL_EXPORT).kind == FULL
    assert ExportReader(MAIN_EXPORT / "result.json").kind == SINGLE_CHAT


def test_owner_id_only_in_full_export():
    assert ExportReader(FULL_EXPORT).owner_id() == fake.ME.id
    assert ExportReader(MAIN_EXPORT).owner_id() is None


def test_full_export_chats():
    chats, messages = read_all(FULL_EXPORT)
    assert {c.type for c in chats.values()} == {
        "personal_chat", "bot_chat", "private_group", "saved_messages"}
    assert chats[fake.MAIN.id].name is None  # deleted account
    assert chats[fake.GHOST.id].name is None
    assert chats[fake.ALEX.id].name == "Alex"
    assert chats[fake.ME.id].type == "saved_messages" and chats[fake.ME.id].name is None
    assert sum(len(m) for m in messages.values()) == 112


def test_times_come_from_unixtime_not_the_readable_date():
    _, messages = read_all(MAIN_EXPORT)
    hi = by_text(messages[fake.MAIN.id], "Hi")
    assert hi.ts == fake._ts("2016-09-01 09:00")
    raw = json.loads((MAIN_EXPORT / "result.json").read_text(encoding="utf-8"))
    [raw_hi] = [m for m in raw["messages"] if m["text"] == "Hi"]
    assert raw_hi["date"] == "2016-09-01T05:00:00"  # the exporting computer's zone: a trap


def test_messages_in_file_order_and_sender_fields():
    _, messages = read_all(MAIN_EXPORT)
    main = messages[fake.MAIN.id]
    assert [m.id for m in main] == sorted(m.id for m in main)
    reply = by_text(main, "Hey! Sorry, just woke up")
    assert reply.sender == f"user{fake.MAIN.id}"
    assert reply.sender_name is None  # deleted account
    mine = by_text(main, "Hi")
    assert mine.sender == f"user{fake.ME.id}" and mine.sender_name == "Sam Fake"


def test_media_in_main_export_points_to_real_files():
    _, messages = read_all(MAIN_EXPORT)
    media = [m.media for m in messages[fake.MAIN.id] if m.media]
    assert sorted(x.kind for x in media) == ["photo", "sticker", "video_message", "voice_message"]
    for x in media:
        assert x.path and (MAIN_EXPORT / x.path).is_file()
        assert x.skipped is None
    voice = next(x for x in media if x.kind == "voice_message")
    assert voice.duration == 42
    sticker = next(x for x in media if x.kind == "sticker")
    assert sticker.emoji == "😂"


def test_media_in_text_only_export_is_marked_not_included():
    _, messages = read_all(FULL_EXPORT)
    media = [m.media for m in messages[fake.MAIN.id] if m.media]
    assert len(media) == 4
    assert all(x.path is None and x.skipped == "not_included" for x in media)


def test_text_and_extras():
    _, messages = read_all(MAIN_EXPORT)
    main = messages[fake.MAIN.id]
    assert by_text(main, "Look at this later")  # formatted text flattened
    edited = by_text(main, "morning! yesterday was fun")
    assert edited.edited_ts == fake._ts("2016-09-03 09:07")
    lunch = by_text(main, "lunch?")
    assert by_text(main, "can't today, sorry").reply_to == lunch.id
    assert by_text(main, "a dog that looks like you").forwarded_from == "Funny Pics"
    [call] = [m for m in main if m.is_service]
    assert call.action == "phone_call" and call.call_duration == 300
    assert call.sender == f"user{fake.ME.id}" and call.media is None


def test_main_chat_is_identical_in_both_exports():
    _, full = read_all(FULL_EXPORT)
    _, single = read_all(MAIN_EXPORT)
    strip = lambda ms: [(m.id, m.ts, m.sender, m.text) for m in ms]  # noqa: E731
    assert strip(full[fake.MAIN.id]) == strip(single[fake.MAIN.id])


def test_message_ids_share_one_counter_across_private_chats():
    _, messages = read_all(FULL_EXPORT)
    ids = [m.id for ms in messages.values() for m in ms]
    assert len(ids) == len(set(ids))


def test_want_skips_messages_of_unwanted_chats():
    chats, messages = read_all(FULL_EXPORT, want=lambda c: c.type == "personal_chat")
    assert len(chats) == 9  # every chat is still announced...
    for chat_id, msgs in messages.items():
        if chats[chat_id].type != "personal_chat":
            assert msgs == []  # ...but only wanted chats get their messages built


def write(tmp_path: Path, data) -> Path:
    path = tmp_path / "result.json"
    path.write_text(json.dumps(data) if not isinstance(data, str) else data, encoding="utf-8")
    return path


def test_problems_and_unknown_fields_are_counted_not_fatal(tmp_path):
    path = write(tmp_path, {
        "name": "X", "type": "personal_chat", "id": 7, "messages": [
            {"id": 1, "type": "message", "date_unixtime": "1472702400", "from": "X",
             "from_id": "user7", "text": "ok", "brand_new_field": 1},
            {"id": 2, "type": "message", "date": "2016-09-01T09:00:00", "text": "no unix time"},
            {"id": 3, "type": "unsupported"},
        ]})
    reader = ExportReader(path)
    items = list(reader.items())
    assert [type(i) for i in items] == [Chat, Message]
    assert reader.problems == {
        "message without date_unixtime (skipped)": 1, "unsupported message (skipped)": 1}
    assert reader.unknown_keys == {"brand_new_field": 1}


def test_sender_as_a_bare_number_is_read_like_user_id(tmp_path):
    # Telegram Desktop writes "user7". Older exports write the number alone.
    msg = {"type": "message", "date_unixtime": "1472702400", "text": "x"}
    path = write(tmp_path, {"name": "X", "type": "personal_chat", "id": 7, "messages": [
        {**msg, "id": 1, "from_id": "user7"},
        {**msg, "id": 2, "from_id": 7},
        {**msg, "id": 3, "from_id": None},
        {"id": 4, "type": "service", "date_unixtime": "1472702400", "actor_id": 9,
         "action": "phone_call", "text": ""},
    ]})
    senders = [m.sender for m in ExportReader(path).items() if isinstance(m, Message)]
    assert senders == ["user7", "user7", None, "user9"]


def test_messages_with_nothing_to_show_are_counted_with_their_fields(tmp_path):
    msg = {"type": "message", "date_unixtime": "1472702400", "from_id": "user7", "text": ""}
    path = write(tmp_path, {"name": "X", "type": "personal_chat", "id": 7, "messages": [
        {**msg, "id": 1, "text": "words"},
        {**msg, "id": 2, "photo": "(File not included.)"},
        {**msg, "id": 3, "media_type": "sticker", "sticker_emoji": "x"},
        {**msg, "id": 4},
    ]})
    reader = ExportReader(path)
    list(reader.items())
    assert reader.blank_messages == 2
    assert reader.blank_fields == {"media_type": 1, "sticker_emoji": 1, "(none)": 1}


def test_reply_to_a_message_in_another_chat_is_not_kept(tmp_path):
    msg = {"type": "message", "date_unixtime": "1472702400", "from_id": "user7", "text": "x"}
    path = write(tmp_path, {"name": "X", "type": "personal_chat", "id": 7, "messages": [
        {**msg, "id": 1},
        {**msg, "id": 2, "reply_to_message_id": 1},
        {**msg, "id": 3, "reply_to_message_id": 1, "reply_to_peer_id": "user7"},
        {**msg, "id": 4, "reply_to_message_id": 1, "reply_to_peer_id": "channel1234"},
    ]})
    replies = [m.reply_to for m in ExportReader(path).items() if isinstance(m, Message)]
    assert replies == [None, 1, 1, None]


def test_chat_without_messages_is_still_listed(tmp_path):
    path = write(tmp_path, {"about": "", "chats": {"about": "", "list": [
        {"name": "Empty", "type": "personal_chat", "id": 9}]}})
    assert list(ExportReader(path).items()) == [Chat(9, "personal_chat", "Empty")]


def test_unfinished_export_is_reported(tmp_path):
    text = (FULL_EXPORT / "result.json").read_text(encoding="utf-8")
    path = write(tmp_path, text[: len(text) // 2])
    with pytest.raises(ExportFormatError, match="ends too early"):
        list(ExportReader(path).items())


@pytest.mark.parametrize("content", ['{"foo": 1}', "<html></html>", "[]", ""])
def test_not_an_export(tmp_path, content):
    with pytest.raises(ExportFormatError):
        ExportReader(write(tmp_path, content))


def test_missing_path():
    with pytest.raises(FileNotFoundError, match="No export found"):
        ExportReader("/nonexistent/export")
