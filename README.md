# OptChat Engine for Hermes

One endless chat instead of many short ones. OptChat Engine replaces how [Hermes Agent](https://github.com/NousResearch/hermes-agent) feeds history to the model: older messages are folded into a tree of short summaries, the recent part stays verbatim, and the agent can zoom back into any summary or search the exact original text. The context sent to the model stays a fixed size however long the chat grows.

**Credits.** The idea is [Victor Taelin](https://x.com/VictorTaelin)'s: see [his gist](https://gist.github.com/VictorTaelin/91837951a5ce5b38f341ec1ba1df6449) and the original [OptMem](https://github.com/VictorTaelin/OptMem). [Dinkum](https://github.com/Dinkum) built the Hermes plugin, [Dinkum/Hermes-OptChat-Plugin](https://github.com/Dinkum/Hermes-OptChat-Plugin). This is a fork of it, renamed `optchat_engine` so it does not clash with other plugins called `optchat`.

![OptChat's summary tree, context view and reusable prefixes](diagrams/memory-flow.gif)

## Is it a fit?

Good fit:

- You keep one long-running conversation with an agent (weeks or months, tens of thousands of messages) and want it to remember earlier details without you managing context.
- You use that conversation from more than one Hermes app, such as the messaging gateway and Desktop.

Not a fit:

- You mostly start fresh chats per task; Hermes's built-in compression is simpler.
- You need it on Windows, or on an unmodified Hermes release (see Requirements).
- You cannot keep a permanent local copy of every message, or send old messages to a model for summarizing.

## Requirements

- macOS or Linux.
- A Hermes source install that includes the context-engine integration this plugin needs. Today that is the tested fork [dpotts34/hermes-agent](https://github.com/dpotts34/hermes-agent) (`main`). The same changes are proposed upstream in [NousResearch/hermes-agent#151679](https://github.com/NousResearch/hermes-agent/pull/151679); no official Hermes release includes them yet.
- A configured model. Summaries run on Hermes's auxiliary task `optchat_engine_summary` (by default, the chat's own model).

Bounded resume, which reopens a very long chat without replaying its whole transcript, also needs the fork's core. Without it, the plugin works, but each resume replays the full transcript.

## Install

Into a separate profile, so your normal Hermes setup is untouched:

```sh
hermes profile create chatmem --clone-from default --no-alias
hermes -p chatmem plugins install dpotts34/Hermes-OptChat-Engine/optchat_engine --enable
hermes -p chatmem optchat_engine setup
```

`setup` selects OptChat Engine as the profile's context engine and turns off features that would compete with it: built-in memory, the built-in compressor, background review and the resume message limit. It saves the old config as `config.before-optchat.yaml`. From a clone of this repo, `python3 install.py --profile chatmem` does the same in one step.

## Use

```sh
hermes -p chatmem                    # chat
hermes -p chatmem --resume latest    # continue after a restart
hermes -p chatmem optchat_engine status   # list archives
hermes -p chatmem optchat_engine export   # export an archive
```

`/new` starts a separate conversation and archive. The agent gets three tools:

| Tool | What it does |
|---|---|
| `optchat_zoom` | Opens a summary line into more detail, down to the original messages |
| `optchat_search` | Finds exact text in the original messages |
| `optchat_date` | Shows when messages were sent |

## Configuration

Settings live under `optchat_engine:` in the profile's `config.yaml`. See [config.example.yaml](config.example.yaml) for every key. The defaults follow Taelin's byte-based recipe: each summary is at most 512 UTF-8 bytes, and the history view is at most 128,000 bytes.

Settings you are most likely to change:

| Key | Default | Meaning |
|---|---|---|
| `view_bytes` | `128000` | Size budget for the history shown to the model |
| `compression_policy` | `eager` | `eager` summarizes as you go; `on_demand` keeps raw history until space runs out |
| `summary_timeout` | `60` | Seconds per summary request |
| `idle_release_seconds` | `60` | Idle time before one Hermes app hands the chat to another |

Changing the summary size or boundary settings on an existing archive needs a migration; see [docs/recovery.md](docs/recovery.md).

## What it stores and sends

- **Stored:** every message, tool call and tool result (tool output is capped at 30,000 characters), copies of attached local or inline images up to 20 MiB each, and summaries. They live in an SQLite archive per conversation under `<profile>/optchat/`, unencrypted, with no automatic deletion. Hermes's own transcript is unchanged.
- **Sent:** old messages and nearby summaries go to your configured summary model, which costs provider tokens. When the agent zooms into an image that was only linked by URL, Hermes fetches that URL. The plugin makes no other network calls.
- **Background work:** summary workers run in the Hermes process while a chat is open.

## Limits

- Summaries are lossy. The exact originals stay available through the tools, but the agent has to look.
- Only one Hermes process writes a conversation's archive at a time. If another app holds the chat, your turn is refused with a message to retry once that app has been idle for `idle_release_seconds`.
- If memory cannot be prepared (for example, a restore fails), the turn is refused instead of sending an unbounded or partial history.
- The tool names match those of the separate catalog plugin `optchat`, so do not enable both in one profile.

## More

- [docs/recovery.md](docs/recovery.md): how archives are identified, and how to recover or migrate them offline
- [CHANGELOG.md](CHANGELOG.md): release notes
- Tests: with a matching Hermes checkout, run `PYTHONPATH="$PWD:/path/to/hermes-agent" python -m pytest -q tests`. No provider or credentials are needed.

## License

[MIT](LICENSE).
