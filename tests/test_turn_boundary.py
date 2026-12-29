"""The current message is found by identity: its wording can change in any way without stopping the turn.

These run against the installed Hermes, so its own merge code decides the merged shapes.
"""
import copy
import random

import pytest

from optchat_engine.hermes_compat import ContextEngineError
from test_identity_recovery import engine_at, message, workspace

turns = pytest.importorskip("session_rules.turns")

ASK = "Three background tasks finished"
EARLIER = "Earlier context the view must still carry"
IMAGE = {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}}


def select(engine, conversation, admitted, wire=None):
    """One request whose last conversation row is the current message."""
    current = conversation[-1]
    engine.begin_turn("turn", conversation, user_message=copy.deepcopy(admitted))
    return engine.select_context(
        [{"role": "system", "content": "host"}, *copy.deepcopy(wire or conversation)],
        conversation_messages=conversation, incoming_message=copy.deepcopy(current))


def one_row(database, content):
    message(database, 1, "earlier", EARLIER)
    message(database, 2, "ask", turns._durable_content(content) or "")
    return [{"role": "user", "content": content, "_row_id": 2}]


def merged_rows(database, first, second):
    """Two unanswered asks folded by Hermes itself."""
    message(database, 1, "earlier", EARLIER)
    message(database, 2, "first", first)
    message(database, 3, "second", second)
    rows = [{"role": "user", "content": first, "_row_id": 2, "message_uid": "first"},
            {"role": "user", "content": second, "_row_id": 3, "message_uid": "second"}]
    turns.repair_message_sequence(None, rows)
    assert len(rows) == 1, "Hermes no longer merges these rows"
    return rows


def view_of(selected):
    return str(selected[:-1])


def test_background_result_note_after_the_message(workspace, engine_at):
    _, _, database = workspace
    live = ASK + "\n\n[Check these results against your last answer. Continue any outstanding work.]"
    selected = select(engine_at(), one_row(database, live), ASK)
    assert selected[-1]["content"] == live
    assert EARLIER in view_of(selected)


@pytest.mark.parametrize("seed", range(12))
def test_no_wording_or_parts_can_stop_an_unmerged_turn(workspace, engine_at, seed):
    _, _, database = workspace
    rng = random.Random(seed)
    def noise():
        return "".join(rng.choice("ab \n[]@:*\u00e9\U0001f600") for _ in range(rng.randrange(40)))
    text = noise() + rng.choice([ASK, ASK.upper(), ASK[:9], "", ASK + ASK]) + noise() + "."
    parts = [{"type": "text", "text": noise()}, {"type": "text", "text": text}, dict(IMAGE),
             {"type": "a_future_part", "data": noise()}]
    rng.shuffle(parts)
    live = parts if seed % 2 else text
    admitted = rng.choice([ASK, "", [{"type": "text", "text": ASK}, dict(IMAGE)], noise()])
    selected = select(engine_at(), one_row(database, live), admitted)
    assert selected[-1]["content"] == live
    assert EARLIER in view_of(selected)


@pytest.mark.parametrize("note", ["", "\n\n[A note Hermes added to the end]"])
def test_a_merged_earlier_ask_is_cut_because_the_view_holds_it(workspace, engine_at, note):
    _, _, database = workspace
    rows = merged_rows(database, "First unanswered ask", ASK + note)
    selected = select(engine_at(), rows, ASK)
    assert selected[-1]["content"] == ASK + note
    assert "First unanswered ask" in view_of(selected)
    assert ASK not in view_of(selected)


def test_a_repeated_ask_is_still_sent_once_more(workspace, engine_at):
    _, _, database = workspace
    selected = select(engine_at(), merged_rows(database, "try again", "try again"), "try again")
    assert selected[-1]["content"] == "try again"


def test_an_unclear_merge_sends_the_whole_message(workspace, engine_at):
    _, _, database = workspace
    rows = merged_rows(database, "First unanswered ask", ASK)
    rows[0]["_merged_turn_prefix"] = "text that is no longer there"
    selected = select(engine_at(), rows, ASK)
    assert selected[-1]["content"] == "First unanswered ask\n\n" + ASK


def test_a_cut_never_drops_the_admitted_ask(workspace, engine_at):
    _, _, database = workspace
    rows = merged_rows(database, ASK, "a later correction")
    selected = select(engine_at(), rows, ASK)
    assert selected[-1]["content"] == ASK + "\n\na later correction"


def test_a_wire_copy_that_differs_from_the_saved_row_is_sent_whole(workspace, engine_at):
    _, _, database = workspace
    rows = merged_rows(database, "First unanswered ask", ASK)
    wire = [{"role": "user", "content": "[rewritten] First ask\n\n" + ASK}]
    assert select(engine_at(), rows, ASK, wire)[-1]["content"] == wire[0]["content"]


def test_every_request_of_a_turn_starts_the_same(workspace, engine_at):
    _, _, database = workspace
    rows = merged_rows(database, "First unanswered ask", ASK)
    engine = engine_at()
    first = select(engine, rows, ASK)
    call = {"role": "assistant", "content": "", "tool_calls": [
        {"id": "c1", "type": "function", "function": {"name": "terminal", "arguments": "{}"}}]}
    result = {"role": "tool", "tool_call_id": "c1", "content": "ok"}
    later = engine.select_context([{"role": "system", "content": "host"}, *copy.deepcopy([*rows, call, result])],
                                  conversation_messages=[*rows, call, result], incoming_message=copy.deepcopy(rows[0]))
    assert later[:len(first)] == first
    assert [m["role"] for m in later[len(first):]] == ["assistant", "tool"]


def test_an_unidentified_current_message_still_stops(workspace, engine_at):
    _, _, database = workspace
    rows = one_row(database, ASK)
    engine = engine_at()
    engine.begin_turn("turn", rows, user_message=ASK)
    with pytest.raises(ContextEngineError, match="one current user row"):
        engine.select_context(copy.deepcopy(rows), conversation_messages=rows,
                              incoming_message={"role": "user", "content": ASK, "_row_id": 99})


def test_rows_that_do_not_line_up_still_stop(workspace, engine_at):
    _, _, database = workspace
    rows = one_row(database, ASK)
    with pytest.raises(ContextEngineError, match="request layout"):
        select(engine_at(), rows, ASK, [{"role": "assistant", "content": "not the message"}])
