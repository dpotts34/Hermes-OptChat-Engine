"""Compatibility for Hermes APIs and message forms that differ between core generations and copies.

Runtime content reads use the current public decoder when available. Older
cores expose only SessionDB's private codec; the writer is used only to seed
test rows and delegates to the core rather than duplicating its storage format.

Image turns have two copies of the same ask: the admitted form (persisted and given to
``pre_llm_call``) ends with ``@image:<path>`` lines; the model-facing form carries the images
as parts with ``[Image attached at: <path>]`` hints (native input) or leading vision notes
(text input). ``image_turn_cut`` matches the two through Hermes's own note parser.

A gateway image turn (the mobile app) admits its saved row instead: the text parts with a
``[screenshot]`` line per image, while the model copy keeps the parts. ``saved_text_turn_cut`` and
``saved_text_cut`` locate the ask in those parts through Hermes's own saved-row projection.

When a plugin or memory injects context into a multimodal ask, Hermes appends it as a durable text part and
stamps the ask (text plus image hints) as ``typed_ask``; ``typed_ask_cut`` starts the ask there.
Without injected context there is no stamp: ``noted_ask_cut`` finds the typed text by its image hints.
"""

import re

_TEXT_TYPES = ("text", "input_text")
_TEXT_IMAGE_NOTE = re.compile(r"\[The user (?:sent|attached) an image")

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


def _unwrap_reference(value):
    # Mirrors Hermes's reference quoting: a value with spaces is wrapped in ` " or '.
    return value[1:-1] if len(value) >= 2 and value[0] == value[-1] and value[0] in "`\"'" else value


def _ask_and_image_refs(text):
    """Split an admitted ask into its typed text and trailing ``@image:`` references."""
    lines, refs = text.split("\n"), []
    while lines and lines[-1].startswith("@image:"):
        refs.insert(0, _unwrap_reference(lines.pop()[len("@image:"):]))
    return "\n".join(lines), refs


def _same_ask(model_text, ask, refs, split_image_notes):
    typed, paths = split_image_notes(model_text)
    return paths == refs and typed.strip() == ask.strip()


def image_turn_cut(live, admitted):
    """Where the admitted image ask begins in Hermes's model-facing copy, or None.

    Returns ``(block, offset)`` like the other cut forms: ``block`` indexes a content list
    (None for a string). Any difference beyond Hermes's image notes (typed text, image
    paths, or image bytes) returns None, so the caller still stops the turn.
    """
    try:
        from agent.image_routing import split_image_notes
    except ImportError:
        return None
    if isinstance(admitted, str) and isinstance(live, str):
        ask, refs = _ask_and_image_refs(admitted)
        if not refs:
            return None
        starts = [m.start() for m in _TEXT_IMAGE_NOTE.finditer(live)
                  if _same_ask(live[m.start():], ask, refs, split_image_notes)]
        return (None, starts[0]) if len(starts) == 1 else None
    if not (isinstance(admitted, list) and isinstance(live, list) and admitted):
        return None
    head, images = admitted[0], admitted[1:]
    if (not isinstance(head, dict) or head.get("type") not in _TEXT_TYPES or not isinstance(head.get("text"), str)
            or not images or any(not isinstance(p, dict) or p.get("type") in _TEXT_TYPES for p in images)):
        return None
    block = len(live) - len(images) - 1
    if block < 0 or live[block + 1:] != images:
        return None
    part = live[block]
    if not isinstance(part, dict) or part.get("type") not in _TEXT_TYPES or not isinstance(part.get("text"), str):
        return None
    ask, refs = _ask_and_image_refs(head["text"])
    if len(refs) != len(images) or not _same_ask(part["text"], ask, refs, split_image_notes):
        return None
    return (block, 0)


def _saved_part_text(part):
    """Hermes's saved-row text for one content part (an image becomes ``[screenshot]``), or None
    when the saved row drops the part or this core has no projection."""
    try:
        from session_rules.turns import _durable_content
    except ImportError:
        return None
    text = _durable_content([part])
    return text if isinstance(text, str) else None


def saved_text(parts):
    """``parts`` as Hermes saves them: each kept part's text joined by newlines, or None."""
    texts = [t for t in map(_saved_part_text, parts) if t is not None]
    return "\n".join(texts) if texts and len(texts) == sum(isinstance(p, dict) for p in parts) else None


def saved_text_cut(parts, offset):
    """``(block, offset)`` in ``parts`` where character ``offset`` of their saved text begins, or None.

    The cut must land at the start of a part or inside a text part; anything else (inside an image
    marker, on a joining newline, past the end) is ambiguous and returns None.
    """
    start = 0
    for block, part in enumerate(parts):
        text = _saved_part_text(part)
        if text is None:
            return None
        if offset == start:
            return block, 0
        if start < offset < start + len(text):
            if not isinstance(part, dict) or part.get("type") not in _TEXT_TYPES:
                return None
            return block, offset - start
        start += len(text) + 1
    return None


def saved_text_turn_cut(live, admitted):
    """Where the admitted saved-row ask begins in the live parts: the one block from which the rest
    projects to exactly ``admitted``. None when no block or more than one does."""
    if not (isinstance(live, list) and isinstance(admitted, str)
            and any(isinstance(p, dict) and p.get("type") not in _TEXT_TYPES for p in live)):
        return None
    blocks = [k for k in range(len(live)) if saved_text(live[k:]) == admitted]
    return (blocks[0], 0) if len(blocks) == 1 else None


def _typed_ask(row):
    try:
        from agent.message_metadata import typed_ask_text
    except ImportError:
        meta = row.get("display_metadata") if isinstance(row, dict) else None
        ask = meta.get("typed_ask") if isinstance(meta, dict) else None
        return ask if isinstance(ask, str) else None
    return typed_ask_text(row)


def _stamped_ask_matches(ask, admitted):
    """The stamped ask is the admitted ask itself, or it followed by Hermes's native image hints
    (an ask that was only Hermes's default caption parses to no typed text)."""
    if ask == admitted:
        return True
    try:
        from agent.image_routing import split_image_notes
    except ImportError:
        return False
    typed, paths = split_image_notes(ask)
    if not paths or not ask.startswith(admitted.rstrip()):
        return False
    return typed.strip() == admitted.strip() or (not typed.strip() and split_image_notes(ask[len(admitted.rstrip()):])[1] == paths)


def noted_ask_cut(live, admitted):
    """Where a native image ask admitted as its typed text alone begins in the live parts, or None.

    Exactly one text part must be that text followed by one Hermes image hint per image part."""
    if not (isinstance(live, list) and isinstance(admitted, str) and admitted.strip()):
        return None
    try:
        from agent.image_routing import split_image_notes
    except ImportError:
        return None
    images = sum(isinstance(p, dict) and p.get("type") not in _TEXT_TYPES for p in live)
    blocks = [k for k, p in enumerate(live)
              if isinstance(p, dict) and p.get("type") in _TEXT_TYPES and isinstance(p.get("text"), str)
              and images and len(split_image_notes(p["text"])[1]) == images and _stamped_ask_matches(p["text"], admitted)]
    return (blocks[0], 0) if len(blocks) == 1 else None


def typed_ask_cut(row, admitted):
    """Where a multimodal ask begins once Hermes appended injected context to it, or None.

    The row's ``typed_ask`` must match the admitted ask; the live parts must hold it as exactly one
    text part, or a saved row must start with it. Anything else returns None."""
    ask = _typed_ask(row)
    if not (isinstance(ask, str) and ask and isinstance(admitted, str) and _stamped_ask_matches(ask, admitted)):
        return None
    content = row.get("content")
    if isinstance(content, str):
        return (None, 0) if content.startswith(ask) else None
    if isinstance(content, list):
        blocks = [k for k, p in enumerate(content)
                  if isinstance(p, dict) and p.get("type") in _TEXT_TYPES and p.get("text") == ask]
        return (blocks[0], 0) if len(blocks) == 1 else None
    return None
