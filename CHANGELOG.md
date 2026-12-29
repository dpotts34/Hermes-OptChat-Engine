# Changelog

## Unreleased

- **Withdrawn messages keep their slot.** A retried, undone or edited message no longer splits the summary tree, so a long chat with many retries can still shrink to its history budget. It shows as `(withdrawn)` until it merges away, and summaries that quoted it are rebuilt without it. The original stays available through `optchat_zoom` with `n=1`.
- Existing archives are upgraded when first opened. Older plugin versions must not open an upgraded archive, so keep a copy if you may need to go back.
- **The current message is found by its identity, not its wording.** Notes, image hints or other text that Hermes or a plugin adds to a message no longer stop the turn; the message is sent as Hermes built it. If an earlier unanswered message was merged in and the new one's start is unclear, both are sent.

## 1.1.2+engine.1

- Renamed to OptChat Engine. The plugin id, package, context engine, config section (`optchat_engine:`), auxiliary task (`optchat_engine_summary`) and CLI command (`hermes optchat_engine`) all changed. Tool names and the `<profile>/optchat/` archive directory are unchanged.
- **Bounded resume:** with a supporting Hermes core, a long chat reopens from a checked archive checkpoint. Hermes then replays only the latest turn instead of the whole transcript.
- **Shared archive writer:** all agents in one Hermes process share a conversation's archive writer.
- **Idle release:** an idle conversation is released after `idle_release_seconds`, so another Hermes app can continue it.

## 1.1.2+identity.3

- Byte-based defaults with strict summary ceilings. Old caches that don't fit the new limits fail before any change is made.
- Controlled cache migration with sealed audit snapshots and navigation of historical child summaries.
- If the summary model keeps returning empty or oversized replies, the original is kept and the job stays queued instead of storing an excerpt.
- Identity recovery algorithm version 5, which needs a new destination for outputs from older recoveries.

## 1.1.2+identity.2

- Messages are identified by UID and content version, with rewind tombstones, per-tool-call identity and restart-safe sync.
- Offline archive recovery with exact source-span checks, address mappings and read-only access to the previous generation.
- Turn liveness counts only committed summary work. Cancellation is prompt, and summary scheduling is fair and in chronological order.
