# Telegram Story

Turn one Telegram chat into a book, with what was happening in your other chats at the same
moments.

> **Recommendation: When exporting from telegram it is better to use Telegram Desktop. Not Telegram app and not Telegram for Mac.**
> Only Telegram Desktop version has valid documentation and format that allows to correctly build side messages.

## The idea

Some conversations matter more than others. Telegram can show you one chat, but it can't show
what was going on around it: the friend you texted while waiting for a reply, or what you said
right after.

Telegram Story takes one chat, your **main chat**, and rebuilds it as a book. Between its
messages, at the exact moments they were sent, it places what you were writing in your other
private chats:

```
  09:00  You   Hi                           ┊ 09:03  You → Alex: I just texted her
                                            ┊ 09:04  Alex: let me know when she answers
  09:15  Main  Hey! Sorry, just woke up
```

Here a reply took 15 minutes, and the book shows what happened during those 15 minutes.

![A chapter of the book, made from the fake export in this repo](docs/book-chapter.png)

## Privacy and safety

This tool handles years of private messages, yours and other people's. It's built around that:

- **Runs only on your computer.** No server, no uploads, no accounts, and no AI reads your
  messages.
- **Never logs into Telegram.** It reads the export that Telegram Desktop makes for you, so it
  can't get your account limited or banned.
- **The book stays offline.** The generated pages make no network requests: fonts are bundled,
  with no CDNs and no analytics.
- **Real data never reaches git.** `.gitignore` keeps exports, settings and generated books out of
  the repo.

The book contains other people's messages too. Keep it private.

## Requirements

- [Telegram Desktop](https://desktop.telegram.org), to export your data
- Python 3.12 or newer
- [uv](https://docs.astral.sh/uv/getting-started/installation/)
- git

## Install

```
git clone https://github.com/AshPierrot/telegram-story.git
cd telegram-story
uv sync
```

## 1. Export your data

You need **two exports** from Telegram Desktop. Telegram's full export can't be limited to a
time period, so one full export with media would download every photo and voice message from
every chat for all the years you've used Telegram. That can be tens of GB, almost none of it
needed. So:

- the first export has **all your chats, text only**, which is all the tool needs for the side
  chats and the statistics;
- the second has **only your main chat, with its media**.

### Export 1: all chats, text only

Telegram Desktop → **Settings → Advanced → Export Telegram data**:

| Option | Setting | Why |
|---|---|---|
| Account information | **On** | Small. Tells the tool which messages are yours. |
| Personal chats | **On** | Required: your side chats are here. |
| Private groups | Optional | Not used yet. |
| All media: photos, videos, voice and round video messages, stickers, GIFs, files | **Off** | Otherwise it downloads every chat's media. |
| Everything else: bot chats, public groups, channels, contacts, stories, active sessions, miscellaneous data | Off | Not used. |
| Format | **Machine-readable JSON** | Required. |

### Export 2: your main chat, with media

Open your main chat → **⋮ → Export chat history**:

| Option | Setting |
|---|---|
| Photos, stickers, voice messages, round video messages | **On**, so they show up in the book |
| Videos, files, GIFs | Your choice. Use the size limit to skip big files. |
| Date range | The whole history |
| Format | **Machine-readable JSON** |

Things to know:

- **Size.** Telegram doesn't show an estimate. Text takes about 0.4 KB per message, so even
  millions of messages come to a few GB at most.
- **Waiting period.** Telegram may make you wait up to 24 hours and confirm the full export from
  another device. This is a normal security step.
- **Where to keep them.** Put the exports on an encrypted disk (FileVault on macOS, BitLocker on
  Windows). Don't put them inside this repo unless they're in the git-ignored `exports/` folder.

## 2. Check your exports

From the `telegram-story` folder, run:

```
uv run telegram-story inspect <full export folder> <main chat export folder>
```

To paste a folder's path, you can drag the folder into the terminal window.

The tool only reads the files. It checks that both exports are complete and readable and that
the main chat is the same in both, then prints a summary like this:

```
[1] DataExport_2026-12-21
    kind:              full export, 1.2 GB
    account info:      found
    chats:             personal_chat 2,140 · private_group 35 · saved_messages 1
    messages:          2,345,678 (calls and other service messages: 12,345)
    ...
[2] ChatExport_2026-12-21
    kind:              single chat (personal_chat), 850.3 MB
    messages:          48,210 (calls and other service messages: 310)
    media files:       6,532 in the export
    ...
Cross-check
    main chat:         found in the full export
    same messages:     48,210 of 48,210 match (same ID and time)
```

The summary has counts only, with no names, IDs or message text, so you can share it when
asking for help.

Want to try it without your own data first? The repo includes a small fake export:

```
uv run telegram-story inspect fixtures/full_export fixtures/main_export
```

## 3. Preview the chapters

Copy the example settings file and open the copy in any text editor:

```
cp story.example.toml story.toml
```

Fill in the paths to your two export folders and your time zone. The other settings (when a
new chapter starts, the recap, and how far around a chapter side messages are collected) have
sensible defaults and are explained in the file. `story.toml` is yours: git ignores it.

Then run:

```
uv run telegram-story outline
```

It splits your main chat into chapters and lists when each one happened and how big it is.
It also shows how many chapters other settings would give, so you can pick the one that fits
how you talk:

```
Main chat       31 messages, Thu 1 Sep 2016 – Wed 7 Sep 2016
Chapters        4 on 4 different days · 1 opens with a recap
  messages      median 6 · largest 16 · 0 with a single message
  length        median 6 h 25 min · longest 19 h 00 min
Side messages   14 placed, from 4 of 5 private chats

Chapters with other gap settings:
  2 h → 11 · 3 h → 10 · 4 h → 7 · 5 h → 4 (now) · 6 h → 4 · 8 h → 3 · 12 h → 2 · 24 h → 2

September 2016
      #  starts        ends                length   msgs   you  them  side chats recap  silence before
      1  Thu  1, 09:00 Fri  2, 04:00  19 h 00 min     16     8     8    10     3
      2  Fri  2, 11:10 Fri  2, 23:00  11 h 50 min      7     3     4     2     1     2  7 h 10 min
```

Like `inspect`, it prints dates and counts only, with no names, IDs or message text. To try it
on the fake data: `uv run telegram-story outline --settings fixtures/story.toml`.

## 4. Build the book

In `story.toml`, under `[book]`, give your book a title and choose what it calls the other
person and you. Then run:

```
uv run telegram-story book
```

The book is written to `output/book` (the `out` setting). Open `index.html` in it with your
browser. It works straight from your disk: no internet, no server. The main chat's media is
linked from your export without taking extra disk space where your system allows it.

To try it on the fake data: `uv run telegram-story book --settings fixtures/story.toml`, then
open `fixtures/book/index.html`.

What's in it:

- **Chapters follow the conversation, not the calendar.** A new chapter starts when the main chat
  goes quiet for **more than 5 hours**, so a talk that runs past midnight stays in one piece. If
  the next chapter starts on the same calendar day, it opens with the **last two messages**
  before the break. Then a "good night" at 4 am and a "good morning" at 11 am appear together,
  and you see what ended and what began.
- **Each chapter opens with its stats:** when it happened, how long it lasted, messages from each
  side, how many side messages and chats, the longest wait for a reply, and the busiest hour.
- **Side messages are margin notes.** Messages from your other private chats that were sent
  during a chapter appear next to the main chat's messages, at the moment they happened. Long
  "meanwhile" stretches fold up. On a phone or in a PDF, they move under the message instead.
  The "Hide side chats" button turns them off when you want only the main chat.
- **One time zone.** All times are shown in the zone you choose, calculated from Telegram's
  exact UTC timestamps.
- **Media.** The main chat's photos and stickers are shown, and its voice and round video
  messages can be played. Side chats come from the text-only export, so their media appears as
  a short note, like "📷 Photo" or "🎤 Voice message, 0:42". An export from another Telegram
  app doesn't record side-chat media at all: those messages read "media not in the export".
- **Made for reading:** book typography, a contents page with every chapter, one page per
  chapter, a dark mode that follows your system, and the ← → keys to turn pages.

## 5. Save as PDF

On the book's cover page, open the book for printing. Print it (Ctrl+P, or ⌘P on a Mac) and
choose **Save as PDF**.

A short book prints from one page, **The whole book on one page** (`print.html` in the book
folder). A browser can't print thousands of pages at once, so a longer book comes in
**volumes** of about 300 pages (`print-01.html`, `print-02.html`…), listed on the cover page
with their dates. Print each volume to its own PDF.

The PDF is book-sized (A5), with numbered pages. Every chapter starts on a new page, and very
short ones follow straight on. The contents links jump to the chapters. Photos, stickers and
video previews are printed; voice and video messages appear as a short note. Side messages
are included, under the message they followed. To leave them out, press "Hide side chats"
before printing.

Chrome and Edge give the best result. In Firefox or Safari, untick **Headers and footers** in
the print dialog: otherwise they print the file's location on your computer (and these
browsers leave out the book's page numbers).

## Limitations

- **Only what Telegram still has.** Deleted messages, cleared chats and chats you left are gone.
  Secret chats can't be exported.
- **Deleted accounts lose their names.** They show as "Deleted Account", but each keeps a
  permanent ID, so different people stay apart.
- **Times are send times.** Telegram doesn't keep when a message was read *(unfortunately)*.
- **Edited messages show only their final text.**

## Development

Run the tests with `uv run pytest`. All development and tests use the fake data in `fixtures/`.

If you open an issue or pull request, **never attach a real export**, a screenshot of real
messages or a generated book. Use fake data.

## Credits

Idea and design by [Ash (@AshPierrot)](https://github.com/AshPierrot). Docs and code are written
together with [Claude Code](https://claude.com/claude-code), Anthropic's AI coding assistant.
Claude works only on fake data and never sees real messages.

The book is set in [Literata](https://github.com/googlefonts/literata) by TypeTogether, under
the SIL Open Font License.

## License

[MIT](LICENSE)
