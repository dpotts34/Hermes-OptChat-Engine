# OptChat Engine: agent notes

## On-disk data

This table is the deletion map: every path the plugin writes or reads at runtime, and whether it can be removed. Any change that adds, moves or stops using an on-disk path updates this table in the same commit, along with "What it stores and sends" in `README.md` and, for recovery or migration paths, `docs/recovery.md`.

| Path | Holds | Deletable? |
|---|---|---|
| `<profile>/optchat/<sha256(session_id)>/` (`chat.db`, `-wal`, `-shm`, `writer.lock`) | Live memory for one chat: originals, image copies, summaries | Only to delete that chat's memory on purpose. Summaries rebuild from `state.db`; stored images and tool output beyond Hermes's own copy do not |
| Each archive's `meta` `recovery_report` / `limit_migration_report` → `source_archive` | Preserved older generation, opened by `archive="previous"` and `generation=N` at exactly the recorded absolute path | Keep while any archive records it |
| `audit-source.db` published by `migrate_summary_limits` | Sealed (`0400`) older generation; its SHA-256 is in the report | Keep; treat as read-only, since editing it breaks the recorded checksum |
| `<profile>/state.db` | Hermes's transcript, read-only to the plugin | Owned by Hermes |

## Preserved generations

Generations link to each other by absolute path, so their location is permanent from the moment they are recorded:

- Choose the final home before running a recovery or migration: `<profile>/optchat-history/`, beside the live `optchat/` folder.
- Moving a generation later means rewriting `source_archive` in every archive that records it. A sealed `audit-source.db` cannot be rewritten, so the generation it points to stays where it is.
- Scratch copies, test homes and debug output go outside both `optchat/` and `optchat-history/`, so a disk cleanup can tell live data from leftovers by folder alone.
