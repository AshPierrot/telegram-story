import json
import shutil
from dataclasses import replace
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from telegram_story import fake
from telegram_story.cli import main
from telegram_story.model import Message
from telegram_story.settings import SettingsError, load_settings
from telegram_story.story import (
    StoryError, arrange, assemble, build_story, chapter_counts, chapter_stats, split_chapters)

FIXTURES = Path(__file__).parent.parent / "fixtures"
ZONE = ZoneInfo("Asia/Karachi")  # UTC+5, like the fake story
H = 3600


@pytest.fixture(scope="module")
def story():
    return build_story(load_settings(FIXTURES / "story.toml"))


def texts(msgs) -> list[str]:
    return [m.text for m in msgs]


def moment(chapter, text):
    [m] = [m for m in chapter.moments if m.main.text == text]
    return m


# ── The scripted fake story ────────────────────────────────────────────────────────────


def test_four_chapters_split_at_silences_over_five_hours(story):
    starts = [c.messages[0].text for c in story.chapters]
    assert starts == ["Hi", "good morning", "morning", "sorry, been busy"]
    assert [len(c.messages) for c in story.chapters] == [17, 7, 5, 3]
    assert story.chapters[0].messages[-1].text == "good night 🌙"  # past midnight, same chapter


def test_recap_only_when_the_break_is_within_one_calendar_day(story):
    ch1, ch2, ch3, ch4 = story.chapters
    assert ch1.recap == ()
    assert texts(ch2.recap) == ["good night", "good night 🌙"]  # 4:00 → 11:10 on Friday
    assert ch3.recap == ()  # Friday 23:00 → Saturday 09:00
    assert ch4.recap == ()


def test_recap_uses_the_configured_time_zone():
    settings = replace(load_settings(FIXTURES / "story.toml"), zone=ZoneInfo("UTC"))
    ch2 = build_story(settings).chapters[1]
    assert ch2.recap == ()  # in UTC the break runs from 23:00 Thursday to 06:10 Friday


def test_recap_can_be_turned_off():
    settings = replace(load_settings(FIXTURES / "story.toml"), recap_messages=0)
    assert all(c.recap == () for c in build_story(settings).chapters)


def test_side_messages_sit_between_the_main_messages_they_happened_between(story):
    ch1, ch2, _, ch4 = story.chapters
    hi = moment(ch1, "Hi")
    assert texts(hi.meanwhile)[:2] == ["I just texted her", "let me know when she answers"]
    assert {"she answered!!", "told you"} <= set(texts(moment(ch1, "look at this view").meanwhile))
    assert texts(moment(ch2, "good morning").meanwhile)[:2] == ["she wrote first today", "finally"]
    assert "she's back" in texts(moment(ch4, "sorry, been busy").meanwhile)


def test_side_messages_come_only_from_private_chats_inside_the_windows(story):
    allowed = {fake.ALEX.id, fake.GHOST.id, fake.JORDAN.id, fake.TAYLOR.id}
    margin = 30 * 60
    for c in story.chapters:
        for s in c.side:
            assert s.chat_id in allowed  # no bot, group, Saved Messages, main chat or Robin
            assert c.stats.start - margin <= s.ts <= c.stats.end + margin
    assert set(story.side_chats) == allowed | {fake.ROBIN.id}  # checked, but nothing in range


def test_chapter_stats(story):
    s = story.chapters[0].stats
    assert (s.messages, s.from_you, s.from_them) == (16, 8, 8)
    assert (s.calls, s.call_seconds) == (1, 300)
    assert s.media == {"photo": 1, "voice_message": 1}
    assert s.longest_reply_them == 4 * H + 29 * 60  # after the call, until "are you still up?"
    assert s.longest_reply_you == 1 * H + 10 * 60  # "are you still up?" → "yes"
    assert s.busiest_hour == 9
    assert s.side_chats >= 2 and s.side_messages == len(story.chapters[0].side)
    assert story.chapters[1].stats.media == {"video_message": 1, "sticker": 1}


def test_owner_is_inferred_when_account_information_is_missing(tmp_path):
    shutil.copytree(FIXTURES, tmp_path, dirs_exist_ok=True)
    result = tmp_path / "full_export" / "result.json"
    data = json.loads(result.read_text(encoding="utf-8"))
    del data["personal_information"]
    result.write_text(json.dumps(data), encoding="utf-8")
    story = build_story(load_settings(tmp_path / "story.toml"))
    assert story.owner == f"user{fake.ME.id}"


def test_swapped_exports_get_a_clear_error(tmp_path):
    settings = load_settings(FIXTURES / "story.toml")
    swapped = replace(settings, full_export=settings.main_export, main_export=settings.full_export)
    with pytest.raises(StoryError, match="swapped"):
        build_story(swapped)


def test_outline_shows_dates_and_counts_but_no_content(capsys):
    assert main(["outline", "--settings", str(FIXTURES / "story.toml")]) == 0
    out = capsys.readouterr().out
    assert "4 on 4 different days · 1 opens with a recap" in out
    assert "5 h → 4 (now)" in out
    assert "4 d 10 h" in out  # the silence before the last chapter
    for secret in ["Sam", "Alex", "Jordan", "Taylor", "good night", "Hi\n", "she answered",
                   str(fake.ME.id), str(fake.MAIN.id), str(FIXTURES)]:
        assert secret not in out, secret


# ── The rules on hand-made messages ─────────────────────────────────────────────────────


def msg(ts: int, id: int, sender: str = "user1", chat: int = 1, text: str = "x") -> Message:
    return Message(chat_id=chat, id=id, ts=ts, sender=sender, sender_name=None, text=text)


def test_gap_of_exactly_the_setting_stays_in_the_chapter():
    a, b, c = msg(0, 1), msg(5 * H, 2), msg(10 * H + 1, 3)
    assert split_chapters([a, b, c], 5 * H) == [[a, b], [c]]


def test_chapter_counts_for_other_settings():
    ms = [msg(0, 1), msg(3 * H, 2), msg(10 * H, 3), msg(40 * H, 4)]
    assert chapter_counts(ms, [2, 5, 24]) == {2: 4, 5: 3, 24: 2}
    assert chapter_counts([], [5]) == {5: 0}


def test_same_second_is_ordered_by_message_id():
    main_msg = msg(100, 11)
    before, after = msg(100, 10, chat=2), msg(100, 12, chat=2)
    lead_in, moments = arrange([main_msg], [before, after])
    assert lead_in == (before,) and moments[0].meanwhile == (after,)


def test_a_missed_call_is_not_time_on_the_phone():
    call = Message(chat_id=1, id=1, ts=0, sender="user1", sender_name=None, text="",
                   is_service=True, action="phone_call", call_duration=60)
    missed = Message(chat_id=1, id=2, ts=600, sender="user2", sender_name=None, text="",
                     is_service=True, action="phone_call")
    s = chapter_stats([call, missed], (), (), "user1", ZONE)
    assert (s.calls, s.call_seconds, s.messages) == (1, 60, 0)


def test_overlapping_windows_give_a_side_message_to_the_closer_chapter():
    groups = [[msg(0, 1)], [msg(6 * H, 2)]]
    near_first, near_second = msg(2 * H, 3, chat=2), msg(4 * H, 4, chat=2)
    chapters = assemble(groups, [near_first, near_second], "user1", ZONE,
                        recap_messages=2, margin=4 * H)
    assert chapters[0].side == [near_first]
    assert chapters[1].side == [near_second]


# ── Settings ────────────────────────────────────────────────────────────────────────────


def write_settings(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "story.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_example_settings_load_once_a_zone_is_set(tmp_path):
    example = (Path(__file__).parent.parent / "story.example.toml").read_text(encoding="utf-8")
    with pytest.raises(SettingsError, match="set \\[time\\] zone"):
        load_settings(write_settings(tmp_path, example))
    s = load_settings(write_settings(tmp_path, example.replace('zone = ""', 'zone = "UTC"')))
    assert s.gap_seconds == 5 * H and s.recap_messages == 2


def test_paths_are_relative_to_the_settings_file_and_defaults_apply(tmp_path):
    path = write_settings(tmp_path, '[exports]\nfull = "a"\nmain = "~/b"\n[time]\nzone = "UTC"\n')
    s = load_settings(path)
    assert s.full_export == tmp_path / "a"
    assert s.main_export == Path("~/b").expanduser()
    assert (s.gap_hours, s.recap_messages, s.margin_minutes) == (5, 2, 30)


@pytest.mark.parametrize("text, error", [
    ('[time]\nzone = "UTC"\n', "missing the \\[exports\\] section"),
    ('[exports]\nfull = "a"\n[time]\nzone = "UTC"\n', "missing exports.main"),
    ('[exports]\nfull = "a"\nmain = "b"\n[time]\nzone = "Mars/Base"\n', "unknown time zone"),
    ('[exports]\nfull = "a"\nmain = "b"\n[time]\nzone = "UTC"\n[chapters]\ngap_hours = 0\n',
     "more than 0"),
    ("not toml at all [", "isn't valid TOML"),
    ('[exports]\nfull = "a"\nmain = "b"\n[time]\nzone = "UTC"\n[chapters]\ngap_hours = "5h"\n',
     "gap_hours must be a number"),
])
def test_bad_settings(tmp_path, text, error):
    with pytest.raises(SettingsError, match=error):
        load_settings(write_settings(tmp_path, text))


def test_missing_settings_file_explains_what_to_do(tmp_path, capsys):
    assert main(["outline", "--settings", str(tmp_path / "story.toml")]) == 1
    assert "Copy story.example.toml to story.toml" in capsys.readouterr().err
