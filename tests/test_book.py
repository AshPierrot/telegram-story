import re
from pathlib import Path
from urllib.parse import unquote
from zoneinfo import ZoneInfo

import pytest

from telegram_story import book as book_module
from telegram_story.book import FOLD_AFTER, write_book
from telegram_story.cli import main
from telegram_story.model import Chat, Media, Message
from telegram_story.settings import Settings, SettingsError, load_settings
from telegram_story.story import Story, assemble, build_story, split_chapters

FIXTURES = Path(__file__).parent.parent / "fixtures"
TZ = ZoneInfo("Asia/Karachi")
H = 3600


@pytest.fixture(scope="module")
def book(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("book")
    settings = load_settings(FIXTURES / "story.toml")
    write_book(build_story(settings), settings, out)
    return out


def page(book: Path, n: int) -> str:
    return (book / "chapters" / f"{n:04d}.html").read_text(encoding="utf-8")


def message_blocks(html: str) -> list[str]:
    return re.split(r'(?=<div class="msg)', html)[1:]


def block_with(html: str, text: str) -> str:
    [block] = [b for b in message_blocks(html) if f'<p class="text">{text}' in b]
    return block


# ── The fake book ───────────────────────────────────────────────────────────────────────


def test_writes_index_chapters_assets_and_media(book):
    assert (book / "index.html").is_file()
    assert sorted(p.name for p in (book / "chapters").iterdir()) == [
        "0001.html", "0002.html", "0003.html", "0004.html"]
    for asset in ["book.css", "book.js", "fonts/Literata.woff2", "fonts/Literata-Italic.woff2",
                  "fonts/OFL.txt"]:
        assert (book / "assets" / asset).is_file(), asset
    media = sorted(str(p.relative_to(book / "media")) for p in (book / "media").rglob("*")
                   if p.is_file())
    assert len(media) == 5  # photo, voice, round video + preview, sticker
    assert any(m.startswith("photos/") for m in media)


def test_nothing_loads_from_the_internet(book):
    for path in book.rglob("*"):
        if path.suffix in (".html", ".css", ".js"):
            text = path.read_text(encoding="utf-8")
            assert "http://" not in text and "https://" not in text, path
            if path.suffix == ".html":
                assert "Content-Security-Policy" in text and "connect-src 'none'" in text


def test_side_messages_sit_next_to_the_message_they_followed(book):
    hi = block_with(page(book, 1), "Hi")
    assert '<aside class="side">' in hi
    assert hi.index("I just texted her") < hi.index("let me know when she answers")
    assert '<p class="chat">Alex</p>' in hi
    hey = block_with(page(book, 1), "Hey! Sorry, just woke up")
    assert "aside" not in hey


def test_chapter_opening(book):
    html = page(book, 1)
    assert "<h1>Thursday, 1 September 2016</h1>" in html
    assert "09:00 – 04:00 the next day · 19 h 00 min" in html
    assert "The beginning" in html
    assert "<dt>You · Main</dt><dd>8 · 8</dd>" in html
    assert "1 photo · 1 voice message" in html
    assert "After 7 h 10 min of silence" in page(book, 2)
    assert "After 4 d 10 h of silence" in page(book, 4)


def test_recap_only_in_the_chapter_that_starts_on_the_same_day(book):
    ch2 = page(book, 2)
    recap = ch2[ch2.index('<section class="recap"'):ch2.index("</section>")]
    assert "Earlier that day" in recap
    assert recap.count('<p class="text">good night') == 2
    assert '<section class="recap"' not in page(book, 3)


def test_dividers_for_long_pauses_and_new_days(book):
    html = page(book, 1)
    assert '<p class="divider gap">3 h 39 min later</p>' in html
    assert '<p class="divider day">Friday, 2 September</p>' in html  # past midnight


def test_media(book):
    html = page(book, 1)
    assert re.search(r'<img src="\.\./media/photos/photo_1%40[^"]+\.jpg"', html)
    assert '<audio controls preload="none" src="../media/voice_messages/' in html
    assert "🎤 Voice message · 0:42" in html
    ch2 = page(book, 2)
    assert 'poster="../media/round_video_messages/' in ch2
    assert '<img class="sticker"' in ch2
    for src in re.findall(r'src="\.\./(media/[^"]+)"', html + ch2):
        assert (book / unquote(src)).is_file()


def test_whole_book_page_for_printing(book):
    html = (book / "print.html").read_text(encoding="utf-8")
    chapters = re.findall(r'<article class="chapter[^"]*" id="chapter-(\d+)"', html)
    assert chapters == ["1", "2", "3", "4"]
    assert re.findall(r'href="#chapter-(\d+)"', html) == chapters  # the contents
    assert 'class="chapter small" id="chapter-4"' in html  # too short for a page of its own
    srcs = re.findall(r'src="(media/[^"]+)"', html)
    assert srcs and all((book / unquote(s)).is_file() for s in srcs)
    # Nothing in the book links to a file: in a saved PDF, a link carries the file's full path.
    for text in [html, page(book, 1), page(book, 2), (book / "index.html").read_text(encoding="utf-8")]:
        assert not re.search(r'href="[^"#]*media/', text)


def test_deleted_side_account_gets_a_numbered_name(book):
    assert '<p class="chat">Deleted account 1</p>' in page(book, 2)


def test_reply_edit_forward_and_call(book):
    ch1, ch3 = page(book, 1), page(book, 3)
    assert '<p class="reply">lunch?</p>' in block_with(ch1, "can&#39;t today, sorry")
    assert "📞 Call · 5 min" in ch1
    assert '<span class="edited">edited</span>' in block_with(ch3, "morning! yesterday was fun")
    assert "Forwarded from Funny Pics" in ch3


def test_navigation(book):
    ch1, ch4 = page(book, 1), page(book, 4)
    assert '<link rel="next" href="0002.html">' in ch1 and 'rel="prev"' not in ch1
    assert '<link rel="prev" href="0003.html">' in ch4 and "The end" in ch4
    # The next chapter is one click away from the bar at the top and from the foot of the page.
    bar, foot = ch1[:ch1.index("<main")], ch1[ch1.index("</main>"):]
    assert '<a class="arrow" rel="next" href="0002.html"' in bar
    assert '<a class="next" rel="next" href="0002.html">' in foot
    assert "Then 7 h 10 min of silence" in foot
    index = (book / "index.html").read_text(encoding="utf-8")
    assert index.count('<li id="ch') == 4 and "4 d 10 h of silence" in index
    assert 'href="chapters/0002.html"' in index and 'title="Opens with a recap"' in index


def test_rebuilding_removes_what_the_last_build_left_behind(book, tmp_path):
    stale = [book / "chapters" / "0005.html", book / "media" / "photos" / "old.jpg",
             book / "print-02.html"]
    for path in stale:
        path.write_text("an older build", encoding="utf-8")
    settings = load_settings(FIXTURES / "story.toml")
    write_book(build_story(settings), settings, book)
    assert (book / "chapters" / "0004.html").is_file()
    assert not any(path.exists() for path in stale)
    assert any((book / "media" / "photos").iterdir())

    (tmp_path / "notes.txt").write_text("someone else's folder", encoding="utf-8")
    with pytest.raises(SettingsError, match="didn't write"):
        write_book(build_story(settings), settings, tmp_path)
    assert [p.name for p in tmp_path.iterdir()] == ["notes.txt"]


def test_book_command(tmp_path, capsys):
    out = tmp_path / "book"
    assert main(["book", "--settings", str(FIXTURES / "story.toml"), "--out", str(out)]) == 0
    assert "Your book is ready: 4 chapters." in capsys.readouterr().out
    assert (out / "index.html").is_file()


# ── Hand-made stories ───────────────────────────────────────────────────────────────────


def msg(ts: int, id: int, sender: str = "user1", chat: int = 9, text: str = "x",
        media: Media | None = None) -> Message:
    return Message(chat_id=chat, id=id, ts=ts, sender=sender, text=text,
                   media=media)


def write(tmp_path: Path, main_msgs: list[Message], side: list[Message] = ()) -> Path:
    chapters = assemble(split_chapters(main_msgs, 5 * H), list(side), "user1", TZ, 2, 1800)
    story = Story(Chat(9, "personal_chat", None), "user1", TZ, 5 * H, tuple(chapters),
                  {2: Chat(2, "personal_chat", "Sam")})
    settings = Settings(full_export=tmp_path, main_export=tmp_path / "export", zone=TZ)
    (tmp_path / "export").mkdir(exist_ok=True)
    write_book(story, settings, tmp_path / "out")
    return tmp_path / "out"


def test_the_covers_picture_keeps_a_night_with_the_day_before_it(book, tmp_path):
    index = (book / "index.html").read_text(encoding="utf-8")
    assert 'viewBox="0 0 7 24"' in index  # a week, in one strip
    # Chapter 1 runs from 09:00 to 04:00: one column, as a day starts at 06:00.
    assert 'data-start="180" data-end="1320"' in index

    year = 365 * 24 * H
    out = write(tmp_path, [msg(0, 1), msg(2 * year, 2)])  # more than a year: a strip for each
    index = (out / "index.html").read_text(encoding="utf-8")
    assert re.findall(r'class="band-name">(\d+)<', index) == ["1969", "1970", "1971"]


def test_message_text_is_escaped(tmp_path):
    out = write(tmp_path, [msg(0, 1, text='<script>alert("hi")</script>'),
                           msg(60, 2, sender="user2", text="<b>bold?</b>")])
    html = (out / "chapters" / "0001.html").read_text(encoding="utf-8")
    assert "<script>alert" not in html and "&lt;script&gt;alert" in html
    assert "&lt;b&gt;bold?&lt;/b&gt;" in html


def test_long_meanwhile_folds_up(tmp_path):
    side = [msg(100 + i, 10 + i, chat=2, text=f"side {i}") for i in range(FOLD_AFTER + 1)]
    out = write(tmp_path, [msg(0, 1), msg(3000, 100, sender="user2")], side)
    html = (out / "chapters" / "0001.html").read_text(encoding="utf-8")
    assert f"<summary>Meanwhile · {FOLD_AFTER + 1} messages in 1 chat</summary>" in html
    whole = (out / "print.html").read_text(encoding="utf-8")
    assert "side 6" in whole and "<details>" not in whole  # nothing folded in print
    assert '<p class="meanwhile">Meanwhile · 7 messages in 1 chat</p>' in whole


def test_side_message_with_nothing_in_the_export_says_so(tmp_path):
    out = write(tmp_path, [msg(0, 1), msg(600, 3)], [msg(60, 2, chat=2, text="")])
    html = (out / "chapters" / "0001.html").read_text(encoding="utf-8")
    assert '<span class="ph">media not in the export</span>' in html


def test_a_long_book_prints_in_volumes(tmp_path, monkeypatch):
    # Six chapters of about five pages each.
    main = [msg(n * 6 * H + i * 60, n * 100 + i, text="word " * 40)
            for n in range(6) for i in range(30)]
    monkeypatch.setattr(book_module, "PRINT_PAGES", 10)
    out = write(tmp_path, main)
    files = sorted(p.name for p in out.glob("print*.html"))
    assert files[0] == "print-01.html" and 3 <= len(files) <= 6
    in_print = [re.findall(r'<article class="chapter[^"]*" id="chapter-(\d+)"',
                           (out / f).read_text(encoding="utf-8")) for f in files]
    assert [n for vol in in_print for n in vol] == ["1", "2", "3", "4", "5", "6"]
    index = (out / "index.html").read_text(encoding="utf-8")
    assert all(f'href="{f}"' in index for f in files)
    assert f"Volume 2 of {len(files)}" in (out / files[1]).read_text(encoding="utf-8")

    monkeypatch.setattr(book_module, "PRINT_PAGES", 300)  # short enough for one page again
    out = write(tmp_path, main)
    assert [p.name for p in out.glob("print*.html")] == ["print.html"]


def test_media_outside_the_export_is_never_linked(tmp_path):
    secret = tmp_path / "secret.jpg"
    secret.write_bytes(b"not for the book")
    escape = Media(kind="photo", path="../secret.jpg")
    out = write(tmp_path, [msg(0, 1, media=escape)])
    html = (out / "chapters" / "0001.html").read_text(encoding="utf-8")
    assert "secret.jpg" not in html and "📷 Photo (file missing)" in html
    assert not (out / "media").exists() or not list((out / "media").rglob("*.jpg"))
