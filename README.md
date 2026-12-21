# Telegram Story

Turn one Telegram chat into a book, with what was happening in your other chats at the same
moments.

> **Status: early planning.** There's no code yet. The design is below, and the MVP is being
> built in small steps (see [Roadmap](#roadmap)).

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

## Privacy and safety

This tool handles years of private messages, yours and other people's. It's built around that:

- **Runs only on your computer.** No server, no uploads, no accounts, and no AI reads your
  messages.
- **Never logs into Telegram.** It reads the export that Telegram Desktop makes for you, so it
  can't get your account limited or banned.
- **The book stays offline.** The generated pages make no network requests: fonts are bundled,
  with no CDNs and no analytics.
- **Real data never reaches git.** `.gitignore` keeps exports, settings and generated books out of
  the repo. Development and tests use fake data in `fixtures/` only.

The book contains other people's messages too. Keep it private.

## How it will work

1. **Export your data** with Telegram Desktop (details below). It's Telegram's own feature.
2. **Find your main chat's ID.** The tool will list your private chats with dates and message
   counts, or you can turn on Telegram Desktop → Settings → Advanced → Experimental settings →
   *Show Peer IDs in Profile*.
3. **Build the book.** The tool reads the export, splits the main chat into chapters, adds the
   side messages and writes a local website you open in your browser. It can also be saved as
   a PDF.

### Exporting your data

Telegram Desktop → **Settings → Advanced → Export Telegram data**:

| Option | Setting | Why |
|---|---|---|
| Account information | **On** | Small. Tells the tool which messages are yours. |
| Personal chats | **On** | Required: your main chat and side chats are here. |
| Private groups | Optional | Not used yet. |
| Bot chats, public groups, channels | Off | Not used. |
| Photos, stickers, voice messages, round video messages | Your choice | Shown in the book if exported. Makes the export bigger and slower. |
| Video files, files, GIFs | Your choice | Optional. Use the size limit to skip big files. |
| Contacts list, story archive | Off | Not used. |
| Active sessions, miscellaneous data | Off | Not used. These hold your devices, IP addresses and account change log. |
| Format | **Machine-readable JSON** | Required. It's also smaller than HTML. |

Things to know:

- **Size.** Telegram doesn't show an estimate. Text takes about 0.4 KB per message, so even
  millions of messages come to a few GB at most. Media adds more.
- **Waiting period.** Telegram may make you wait up to 24 hours and confirm the export from
  another device. This is a normal security step.
- **Where to keep it.** Put the export on an encrypted disk (FileVault on macOS, BitLocker on
  Windows). Don't put it inside this repo unless it's in the git-ignored `exports/` folder.

## The book

This is the planned design, and every number in it will be a setting.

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
- **One time zone.** All times are shown in the zone you choose,
  calculated from Telegram's exact UTC timestamps.
- **Media.** Photos and stickers are shown, and voice and round video messages can be played,
  if they're in your export.
- **Made for reading:** book typography, a contents page, and one page per chapter.

To get accurate and complete results without downloading 100 GB of irrelevant data, it is recommended to create two exports:

The first export should contain messages only and cover the entire Telegram chat portfolio. This ensures that side chats and statistics are displayed correctly.
The second export should include all media to provide a complete picture of the Main chat.

This approach helps collect all relevant data while avoiding the unnecessary complexity of downloading large files across all Telegram data.

The main reason for this approach is that Telegram currently does not allow time-period filters when exporting data. This limitation may be addressed in a future version.

The code already supports working with two separate exports, so no additional steps are required.

## Limitations

- **Only what Telegram still has.** Deleted messages, cleared chats and chats you left are gone.
  Secret chats can't be exported.
- **Deleted accounts lose their names.** They show as "Deleted Account", but each keeps a
  permanent ID, so different people stay apart.
- **Times are send times.** Telegram doesn't keep when a message was read *(unfortunately)*.
- **Edited messages show only their final text.**

## Development

Python 3.12+ and [uv](https://docs.astral.sh/uv/). All development and tests use fake data in
`fixtures/`.

If you open an issue or pull request, **never attach a real export**, a screenshot of real
messages or a generated book. Use fake data.

## Credits

Idea and design by [Ash (@AshPierrot)](https://github.com/AshPierrot). Docs and code are written
together with [Claude Code](https://claude.com/claude-code), Anthropic's AI coding assistant.
Claude works only on fake data and never sees real messages.

## License

[MIT](LICENSE)
