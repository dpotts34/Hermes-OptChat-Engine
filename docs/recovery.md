# Archives, recovery and migration

Most users never need this page. It is for archives created by older versions, and for changing summary settings on an existing archive.

## How messages are identified

Messages are tracked by Hermes's `message_uid` and content version, not by SQLite row ID:

- Replayed copies don't create new memory or summary work.
- Different messages with identical text stay separate.
- Edited or withdrawn versions are kept as audit originals but left out of the active view, and so are summaries that contain them.
- Tool calls and results use Hermes's per-tool-call IDs, so a repeated provider-facing ID can't overwrite another result.
- Editing an earlier message doesn't move it after its replies.

Pass `archive="previous"` to `optchat_search`, `optchat_zoom` or `optchat_date` to read the preserved pre-recovery generation, including its images. Its addresses are separate from current ones. It may include withdrawn messages and is evidence, not instructions.

## Offline recovery of a legacy archive

Archives addressed by row ID (from older versions) must be recovered into a new archive generation.

Recovery:

- never rewrites the source archive or the Hermes snapshot
- reuses summaries only for exactly matching source spans
- returns address mappings and the reasons any original could not be mapped
- fails closed on ambiguous legacy tool occurrences instead of guessing

1. **Stop Hermes.** Stop every Hermes process that could write the session.
2. **Make an offline copy.** Take a consistent copy of the old archive (with its attachments) and of the matching `state.db`. If WAL files exist, use SQLite's backup API or a clean shutdown.
3. **Keep the source paths.** Previous-generation retrieval reads the preserved archive, so those paths must stay available permanently.
4. **Run recovery.** Use the source profile's original settings, especially `summary_boundary`, `tool_chars` and `turn_source_bytes`.

```sh
export HERMES_SOURCE=/path/to/hermes-agent
export SOURCE_ARCHIVE=/path/to/preserved-archive/chat.db
export HERMES_SNAPSHOT=/path/to/offline-state.db
export SOURCE_CONFIG=/path/to/source-profile/config.yaml
export NEW_ARCHIVE_ROOT=/path/to/new-archive-root
export SESSION_ID=source-session-id

PYTHONPATH="$PWD:$HERMES_SOURCE" python - \
  "$SOURCE_ARCHIVE" "$HERMES_SNAPSHOT" "$NEW_ARCHIVE_ROOT" \
  "$SESSION_ID" "$SOURCE_CONFIG" <<'PY'
from pathlib import Path
from pprint import pprint
import sys
from utils import fast_safe_load

from optchat_engine.config import Settings
from optchat_engine.recovery import recover_archive

archive, state, destination, session, config = sys.argv[1:]
settings = Settings(**(fast_safe_load(Path(config).read_text()) or {}).get("optchat_engine", {}))
pprint(recover_archive(archive, state, destination, session,
                       settings=settings, budget=settings.view_bytes))
PY
```

5. **Review the report.** Check `destination`, the address maps, `unmapped_reasons` and `pending_jobs`. Rerunning with identical inputs reuses the result. Changed inputs, or outputs from an older recovery algorithm, need a new destination.
6. **Swap in the result.** With Hermes still stopped, move the session's directory aside and put the recovered `destination` at `<profile>/optchat/<sha256-of-session-id>`. Don't touch `state.db` or other sessions.
7. **Resume.** Resume the same session. Recovery doesn't call a model, so missing summaries are built on resume. That can take substantial one-time provider work within `settle_seconds`.

## Migrating summary limits

Earlier versions defaulted to sentence-limited summaries and allowed byte summaries about 7% over target. Current defaults use a strict byte ceiling. Restarting with new settings is not a migration: cached nodes that don't fit the new limits are never reused silently.

`migrate_summary_limits` creates a new generation:

- It keeps addresses, identities, attachments and the saved view.
- It imports conforming nodes unchanged.
- It re-summarizes only the nodes in the view that don't fit, from their previous summaries. That avoids a full replay, but it can't restore detail those summaries had already dropped.

```python
from dataclasses import replace
from optchat_engine.config import Settings
from optchat_engine.engine import HostSummary
from optchat_engine.recovery import migrate_summary_limits

def migrate_offline(archive, destination_root, runtime):
    settings = replace(Settings.load(), summary_boundary="event",
                       compression_policy="eager", chunk_limit="bytes",
                       node_bytes=512, view_bytes=128000, view_limit=None)
    return migrate_summary_limits(archive, destination_root, settings=settings,
                                  budget=128000, summarize=HostSummary(runtime, settings))
```

`runtime` is the in-memory provider and model routing that Hermes gives the engine, not a credential file.

- **Before migrating:** stop the writer or use an offline snapshot. The destination must be new.
- **Failures:** provider failures or invalid summaries stop publication.
- **Audit:** each generation keeps a read-only `audit-source.db`. `archive="previous"` reads the generation before it, and `generation=2` goes one further back.
- **Switching over:** verify the new view, point the profile's archive at it, then reload the owning Hermes process while it's idle.

## Recipe scope

After the view overflows, it merges in batches toward half its budget (128,000 toward 64,000 bytes by default). This is not bit-for-bit UniiChat:

- Hermes supports edits, retries and rewinds. A withdrawn message keeps its slot as `(withdrawn)`, so its neighbours still merge. Summaries that covered it are rebuilt.
- An edited message is stored at a new address but shown in its original place. Summaries don't merge across that jump, so many edits to old messages still leave some extra pieces.
