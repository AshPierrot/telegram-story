# Telegram Story: rules for Claude

A local tool that turns one Telegram chat (the **main chat**) into a readable book and places,
at the right moments, what the user was writing in their other private chats. The input is the
official Telegram Desktop export. Everything runs on the user's own computer.

This repo is public and meant to be forked. Keep personal details about any user, their chats
or their data out of every tracked file.

## Priorities, in order

1. **Never put the user's Telegram account at risk.** This beats speed, features and
   convenience every time.
2. **MVP first, then small iterations.** One step at a time. Don't build ahead of the current
   step.

The README is for people who want to use the project: the idea, requirements, and how to run
it. Keep internal details and side notes out of it. The user owns its wording, so suggest README
changes and make them only when asked. Update it when a step changes how the tool is run.

## Hard rules

### Privacy
- **Never search for, open or read real Telegram data**: exports, backups (HTML or JSON),
  media, generated books, or databases built from them. That covers `data/`, `exports/`,
  `output/`, any `result.json`, and any `DataExport_*` or `ChatExport_*` folder anywhere on disk.
- **Real messages never pass through an AI model.** When debugging a real run, ask the user for
  counts, errors and tracebacks, never message content.
- Build and test **only on fake data** in `fixtures/`.
- Never publish, upload or send output anywhere. The generated book makes **no network
  requests**: fonts and scripts are bundled, with no CDNs and no analytics.
- Never guess who a deleted account was, and never mine messages for name clues. Naming is done
  by hand by the user, in a later iteration.
- Before every commit, check `git status` and make sure no real data is staged.

### Account safety
- The tool **never logs into Telegram**. Its only source is the official Telegram Desktop
  export, so it can't affect the account.
- If a feature ever seems to need the Telegram API, stop and discuss it with the user first.
  If it is agreed: read-only requests only, inside a takeout session, with the user's own
  api_id, about one request every 2 seconds. On a FloodWait it backs off, and if the wait is
  over ~2 minutes it saves progress and stops. It must be resumable, use one reused session
  with a lock file (never two copies running) and no VPN. The user logs in from their own
  terminal and ends the session afterwards. Filter by date and ID, never scan everything.

## MVP scope

In: the main chat, plus messages from the user's other **private** chats sent during the main
chat's chapters, rendered as a book.

Out until the user asks: groups, channels, bots, Saved Messages, naming deleted accounts, a
reader for a whole side chat, any Telegram API access.

## Design decisions

- **Input: two JSON exports.** (1) The full export (Settings → Advanced → Export Telegram
  data), **text only**, for the side chats. (2) The main chat's own export (chat → ⋮ → Export
  chat history), **with media**. A full export with media would pull every chat's media for
  all years. The main chat is read from export 2, side chats from export 1, and `inspect`
  cross-checks that both copies of the main chat match. `personal_information.user_id` tells
  the user's own messages apart. `result.json` can be gigabytes, so it's parsed as a stream
  (`ijson`) and never loaded whole.
- **Export format facts** (from Telegram Desktop's `export_output_json.cpp`): `date_unixtime`
  is a string. A media file that wasn't exported keeps its key, with a note in brackets
  instead of a path. Deleted accounts have `"from": null` but keep `from_id`. A single-chat
  export has the chat object at the root. Older exports write `from_id` as a bare number
  (`123`), not `"user123"`: the reader turns both into `"user123"`.
- **Time:** use only `date_unixtime` / `edited_unixtime`, converted to a configured IANA time
  zone (e.g. `Europe/London`). The export's readable `date` is in the exporting computer's
  local zone: ignore it.
- **Chapters:** a gap of **more than 5 hours** between main-chat messages starts a new chapter.
  If the new chapter starts on the **same calendar day** (in the configured zone) as the
  previous chapter ended, it opens with the previous chapter's **last 2 messages** as faded
  context, so the reader sees what ended and what began. All three numbers are settings.
- **Side messages:** private-chat messages sent during a chapter (plus a margin, proposed 30 min,
  before its first and after its last message) sit between the main-chat messages they happened
  between, like margin notes. Long "meanwhile" stretches fold up. Nothing is shown in the gaps
  between chapters.
- **Chapter stats:** time span, messages (you / them), side messages and side chats, longest wait
  for a reply, busiest hour, and so on. Small chapters get a one-line summary.
- **Look:** a book printed in two inks. Blue is always the user, red is always the other person,
  and neither is used for anything else (links and buttons are ink-coloured). Side chats have
  their own colours, with no blues. The cover and the foot of each chapter are deep blue. Small
  text stays readable: sentence case, no pale grey.
- **Cover:** its picture shows every hour with messages, one column per day (a day runs from
  6:00 to 6:00, so nights stay whole), one strip per calendar year, or a single strip for a story of
  up to a year. Pointing at it names the nearest chapter and a click opens it. Then the
  contents with a list of months beside them, and the print volumes last.
- **Getting around:** the bar at the top stays in view (contents, previous, next, side chats),
  and the foot of a chapter shows the silence that follows and the next chapter. The browser's
  local storage remembers the place (a chapter and message number, never text) for "Continue".
- **Output:** a static local website styled like a book. `print.html` holds the whole book on
  one page; the browser's "Save as PDF" turns it into an A5 book with numbered pages. A book
  over about 300 pages prints in volumes instead (`print-01.html`, `print-02.html`…), cut
  between chapters: a browser lays out every page before it shows the print dialog, and a
  real book of thousands of pages never opened in Safari. `book.py` estimates the pages from the
  print styles. The estimate was checked against Chrome's PDFs of fake books (within about
  3%): recheck it after changing the print styles.
  Exported media (photos, stickers, voice and round video messages) is shown when present. A
  message whose file was skipped (`file_skip_reason`) gets a placeholder.
- **Stack (tentative):** Python 3.12+, `uv`, `ijson`, `Jinja2`.

## Plan

The real exports take a long time, so every step is built and tested on fake data first. The
user then checks it on their real exports, with output that is safe to share.

1. **Done: read and check exports.** Streaming reader, fake export pair, `inspect`.
2. **Done: chapters and side messages.** `story.toml` settings, chapter splitting, same-day
   recaps, side messages placed between main-chat messages, chapter stats, and `outline`.
3. **Done: the book.** `telegram-story book` writes a local website: cover and
   contents, one page per chapter with stats, recap, margin notes, day and pause dividers,
   media, dark mode and print styles.
4. **Done: PDF.** `print.html`: cover, contents and every chapter on one page, with print
   styles for A5 pages, page numbers and chapter breaks. Long books print in volumes.

**Status: the MVP is done, checked on real exports, and frozen.** Change it only to fix a
real bug, or when the user asks.

Later, only when the user asks: a list of noisy side chats to skip, naming deleted accounts by
hand, reading a side chat in full, groups.

## Repo layout

- `src/telegram_story/`: `reader.py` (streaming export reader), `model.py` (Chat, Message,
  Media), `settings.py` (story.toml), `story.py` (chapters, recaps, side messages, stats),
  `outline.py` (the outline report), `book.py` (the book), `fmt.py` (dates and durations),
  `fake.py` (fake export generator), `cli.py` (commands).
- `src/telegram_story/templates/` (Jinja2, autoescaped) and `assets/` (CSS, JS, Literata
  fonts subset to Latin and Cyrillic, with OFL.txt). `book.py` makes every layout decision.
  The templates only display it.
- The book must stay offline: every page carries a Content Security Policy that blocks network
  access, and there are no external URLs in templates or assets. Tests check both. Media is
  hard-linked or copied from the main export and never linked from outside it.
- The book writes only into a new or empty folder, or one it marked before with
  `.telegram-story-book`. A rebuild removes the pages and media the last build left behind.
- A saved PDF must not carry this computer's file paths. Pages never link to media, the book
  script removes other links while printing, and the print styles fill the page margins so
  the browser can't print its own header and footer (which show the file's location).
- `book.css` starts from the narrow layout, which phones and print share. Wider screens add to
  it inside `@media screen`: names in the gutter, then side chats in the margin.
- `docs/book-chapter.png`: README screenshot of the fake book. Retake it from the fake data
  only.
- In `story.py`, reading from the exports is kept apart from the pure functions
  (`split_chapters`, `assemble`, `arrange`, `chapter_stats`), which tests call on hand-made
  messages.
- `story.example.toml`: the documented settings template. `fixtures/story.toml` points at the
  fake exports and is written by `make-fake`.
- `tests/`: pytest, fake data only.
- `fixtures/`: fake exports generated by `fake.py`. Safe to commit and for Claude to read.
- `data/`, `exports/`, `output/`, `story.toml`: real data and personal settings. Git-ignored,
  and Claude never reads them.

## Commands

- `uv run pytest`: run the tests.
- `uv run telegram-story make-fake fixtures`: regenerate the fixtures after changing `fake.py`.
  A test fails if they drift. Add `--filler 1000000` and write to a scratch folder to test
  speed and memory on a big export.
- `uv run telegram-story inspect FULL_EXPORT MAIN_EXPORT`: content-free summary of real
  exports.
- `uv run telegram-story outline [--settings PATH]`: chapter dates and counts, plus how many
  chapters other gap settings would give.
- `uv run telegram-story book [--settings PATH] [--out DIR]`: write the book.
  `--settings fixtures/story.toml` writes the fake one to `fixtures/book/` (git-ignored).
- To look at the fake book: serve `fixtures/book` with `python3 -m http.server` on
  127.0.0.1, then screenshot it with headless Chrome. For the PDF, use headless Chrome's
  `--print-to-pdf` on `fixtures/book/print.html`. The fake book is one volume: to see volumes,
  build a large book of made-up messages in a scratch folder. Never do this with a real book.
- The user runs `inspect` and `outline` on real data, and their output is all they paste back. Keep them
  content-free: no names, IDs, message text or full paths. Tests enforce this.
