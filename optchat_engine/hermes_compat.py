"""Compatibility for Hermes APIs and message forms that differ between core generations and copies.

Runtime content reads use the current public decoder when available. Older
cores expose only SessionDB's private codec; the writer is used only to seed
test rows and delegates to the core rather than duplicating its storage format.

Hermes marks a user row it merged with an earlier unanswered one. ``merged_ask_prefix`` and ``without_prefix``
use that marker to find where the current ask starts, without comparing the ask's own text.
"""

_TEXT_TYPES = ("text", "input_text")

try:
    from agent.context_engine import ContextEngineError
except ImportError:
    class ContextEngineError(RuntimeError):
        """Fallback base for core versions without the legacy fail-turn exception."""


def decode_content(value):
    try:
        from session_rules.turns import decode_content
    except (ImportError, AttributeError):
        from hermes_state import SessionDB
        decode_content = SessionDB._decode_content
    return decode_content(value)


def encode_content(value):
    """Encode fixture content with the active core's writer; not used at runtime."""
    try:
        from persistence.sqlite.conversation._store.messages import _encode_content
    except (ImportError, AttributeError):
        from hermes_state import SessionDB
        _encode_content = SessionDB._encode_content
    return _encode_content(value)


def tool_call_id_apis():
    try:
        from session_rules.turns import coalesce_tool_call_id, tool_call_id_variants
    except (ImportError, AttributeError):
        from agent.message_sanitization import coalesce_tool_call_id, tool_call_id_variants
    return coalesce_tool_call_id, tool_call_id_variants


_MERGE_MARKS = ("_absorbed_row_ids", "_absorbed_message_uids", "_merged_turn_prefix")


def merged_ask_prefix(row, admitted):
    """``(merged, prefix)``: whether Hermes merged earlier user rows into ``row``, and the text before its
    newest one (None when Hermes did not record it, or when cutting there would drop the admitted ask)."""
    merged = any(row.get(mark) for mark in _MERGE_MARKS)
    prefix, content = row.get("_merged_turn_prefix"), row.get("content")
    if not (isinstance(prefix, str) and prefix and isinstance(content, str) and content.startswith(prefix + "\n\n")):
        return merged, None
    prefix += "\n\n"
    if admitted and admitted in prefix and admitted not in content[len(prefix):]:
        return merged, None
    return merged, prefix


def _saved_part_text(part):
    """Hermes's saved-row text for one content part (an image becomes ``[screenshot]``), or None
    when the saved row drops the part or this core has no projection."""
    try:
        from session_rules.turns import _durable_content
    except ImportError:
        return None
    text = _durable_content([part])
    return text if isinstance(text, str) else None


def without_prefix(content, prefix):
    """``content`` after ``prefix``, or None when it does not start with it or nothing would remain.

    Hermes rebuilds a saved image row as parts on the wire, so a list is read as its saved text:
    each part's text, joined by newlines."""
    if isinstance(content, str):
        return content[len(prefix):] or None if content.startswith(prefix) else None
    if not isinstance(content, list):
        return None
    for block, part in enumerate(content):
        if not prefix:
            return content[block:]
        text = _saved_part_text(part)
        if text is None:
            return None
        if prefix.startswith(text + "\n"):
            prefix = prefix[len(text) + 1:]
        elif text.startswith(prefix) and text != prefix and isinstance(part, dict) and part.get("type") in _TEXT_TYPES:
            return [{**part, "text": part["text"][len(prefix):]}, *content[block + 1:]]
        else:
            return None
    return None
