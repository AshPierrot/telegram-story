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
   step. The README is written together with the user: don't rewrite its sections alone.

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

- **Input:** Telegram Desktop → Settings → Advanced → Export Telegram data, **JSON** format.
  `personal_information.user_id` tells the user's own messages apart. `result.json` can be
  gigabytes, so parse it as a stream (e.g. `ijson`) and never load it whole.
- **Time:** use only `date_unixtime` / `edited_unixtime`, converted to a configured IANA time
  zone (e.g. `Asia/Tashkent`). The export's readable `date` is in the exporting computer's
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
- **Output:** a static local website styled like a book, with print styles so it saves to PDF.
  Exported media (photos, stickers, voice and round video messages) is shown when present. A
  message whose file was skipped (`file_skip_reason`) gets a placeholder.
- **Stack (tentative):** Python 3.12+, `uv`, `ijson`, `Jinja2`.

## Repo layout

- `fixtures/`: fake data only. Safe to commit and for Claude to read.
- `data/`, `exports/`, `output/`, `story.toml`: real data and personal settings. Git-ignored,
  and Claude never reads them.
