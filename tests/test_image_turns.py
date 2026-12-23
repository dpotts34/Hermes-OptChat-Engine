"""Image turns: Hermes's model copy of the ask differs from its admitted copy only in image notes."""
import copy

import pytest

from optchat_engine.hermes_compat import ContextEngineError
from test_identity_recovery import PNG_BYTES, engine_at, message, workspace

image_routing = pytest.importorskip("agent.image_routing")

PROMPT = "make another prototype that feels like this image"
ROW = 2


def image_at(tmp_path, name="upload.png", data=PNG_BYTES):
    path = tmp_path / name
    path.write_bytes(data)
    return str(path)


def admitted_refs(paths):
    # Hermes persists the ask (and hands pre_llm_call) caption first, then one directive per image.
    from agent.context_references import format_reference_value
    return "\n".join(f"@image:{format_reference_value(p)}" for p in paths)


def run_turn(engine, database, admitted, live, durable):
    message(database, 1, "earlier", "Earlier context the view must still carry")
    message(database, ROW, "image-ask", durable)
    current = {"role": "user", "content": copy.deepcopy(live), "_row_id": ROW}
    engine.begin_turn("image-turn", [current], user_message=copy.deepcopy(admitted))
    return engine.select_context([{"role": "system", "content": "host"}, copy.deepcopy(current)],
                                 conversation_messages=[current], incoming_message=current)


def native_turn(paths, prompt=PROMPT):
    live, skipped = image_routing.build_native_content_parts(prompt, paths)
    assert not skipped and len(live) == len(paths) + 1
    refs = admitted_refs(paths)
    admitted = [{"type": "text", "text": f"{prompt}\n{refs}" if prompt else refs}, *copy.deepcopy(live[1:])]
    return admitted, live


@pytest.mark.parametrize("prompt,names", [(PROMPT, ["upload.png"]), ("", ["upload.png"]),
                                          (PROMPT, ["first.png", "second shot.png"])])
def test_native_image_turn_keeps_images_and_hints_in_the_request(workspace, engine_at, tmp_path, prompt, names):
    _, _, database = workspace
    paths = [image_at(tmp_path, name) for name in names]
    admitted, live = native_turn(paths, prompt)
    selected = run_turn(engine_at(), database, admitted, live, prompt + "\n[screenshot]" * len(paths))
    assert selected[-1]["content"] == live
    assert "Earlier context the view must still carry" in str(selected)


def test_native_image_turn_after_a_wire_only_note(workspace, engine_at, tmp_path):
    _, _, database = workspace
    admitted, live = native_turn([image_at(tmp_path)])
    noted = [{"type": "text", "text": "[Desktop surface note]"}, *live]
    selected = run_turn(engine_at(), database, admitted, noted, PROMPT + "\n[screenshot]")
    assert selected[-1]["content"] == live


def test_text_mode_image_turn_keeps_the_vision_note(workspace, engine_at, tmp_path):
    _, _, database = workspace
    path = image_at(tmp_path)
    note = (f"[The user attached an image: upload.png]\n"
            f"[Examine it with the vision_analyze tool using image_url: {path}]")
    live = f"{note}\n\n{PROMPT}"
    selected = run_turn(engine_at(), database, f"{PROMPT}\n@image:{path}", live, f"{PROMPT}\n@image:{path}")
    assert selected[-1]["content"] == live


def saved_text(live):
    # Hermes hands pre_llm_call the gateway's saved row: text parts kept, each image a ``[screenshot]`` line.
    from session_rules.turns import _durable_content
    return _durable_content(live)


def run_replayed_turn(engine, database, saved, wire, admitted):
    # A row rebuilt from the session DB stays text; only the wire copy gets its image back (image_replay).
    message(database, 1, "earlier", "Earlier context the view must still carry")
    message(database, ROW, "image-ask", saved)
    current = {"role": "user", "content": saved, "_row_id": ROW}
    engine.begin_turn("image-replay", [current], user_message=admitted)
    return engine.select_context([{"role": "system", "content": "host"},
                                  {"role": "user", "content": copy.deepcopy(wire), "_row_id": ROW}],
                                 conversation_messages=[current], incoming_message=current)


def test_gateway_image_turn_admitted_as_its_saved_text(workspace, engine_at, tmp_path):
    # Mobile app: the live row is text + image parts; the admitted ask is the saved "...\n[screenshot]" text.
    _, _, database = workspace
    live, _ = image_routing.build_native_content_parts(PROMPT, [image_at(tmp_path)])
    selected = run_turn(engine_at(), database, saved_text(live), live, saved_text(live))
    assert selected[-1]["content"] == live


def test_retried_image_turn_replayed_from_its_saved_row(workspace, engine_at, tmp_path):
    _, _, database = workspace
    live, _ = image_routing.build_native_content_parts(PROMPT, [image_at(tmp_path)])
    selected = run_replayed_turn(engine_at(), database, saved_text(live), live, saved_text(live))
    assert selected[-1]["content"] == live
    assert "Earlier context the view must still carry" in str(selected)


def test_follow_up_merged_onto_an_unanswered_image_row(workspace, engine_at, tmp_path):
    # The replayed wire copy of the merged row splits around the image; the tail is the new ask alone.
    _, _, database = workspace
    live, _ = image_routing.build_native_content_parts(PROMPT, [image_at(tmp_path)])
    follow_up = "what about the colours?"
    wire = [*live, {"type": "text", "text": "\n" + follow_up}]
    selected = run_replayed_turn(engine_at(), database, saved_text(wire), wire, follow_up)
    assert selected[-1]["content"] == [{"type": "text", "text": follow_up}]


def test_saved_text_image_ask_with_different_typed_text_still_stops(workspace, engine_at, tmp_path):
    _, _, database = workspace
    path = image_at(tmp_path)
    admitted = saved_text(image_routing.build_native_content_parts(PROMPT, [path])[0])
    live, _ = image_routing.build_native_content_parts(PROMPT + " and also delete the old one", [path])
    with pytest.raises(ContextEngineError, match="content-block boundary|changed the admitted user content"):
        run_turn(engine_at(), database, admitted, live, admitted)


CONTEXT = "PLUGIN MODE ACTIVE\n\nper-turn instructions a pre_llm_call plugin injected"


def with_context(prompt, path):
    # A multimodal ask with injected context: Hermes stamps the ask as ``typed_ask`` and appends the
    # context as a durable text part (turn_context._append_multimodal_context).
    live, _ = image_routing.build_native_content_parts(prompt, [path])
    return [*live, {"type": "text", "text": CONTEXT}], live[0]["text"]


@pytest.mark.parametrize("prompt,admitted", [(PROMPT, PROMPT),
                                             ("", "What do you see in this image?")])
def test_image_turn_with_appended_plugin_context(workspace, engine_at, tmp_path, prompt, admitted):
    _, _, database = workspace
    live, ask = with_context(prompt, image_at(tmp_path))
    message(database, 1, "earlier", "Earlier context the view must still carry")
    message(database, ROW, "image-ask", saved_text(live))
    current = {"role": "user", "content": copy.deepcopy(live), "_row_id": ROW,
               "display_metadata": {"typed_ask": ask}}
    engine = engine_at()
    engine.begin_turn("image-context", [current], user_message=admitted)
    selected = engine.select_context([{"role": "system", "content": "host"}, copy.deepcopy(current)],
                                     conversation_messages=[current], incoming_message=current)
    assert selected[-1]["content"] == live


def test_retried_image_turn_with_appended_plugin_context(workspace, engine_at, tmp_path):
    _, _, database = workspace
    live, ask = with_context(PROMPT, image_at(tmp_path))
    message(database, 1, "earlier", "Earlier context the view must still carry")
    message(database, ROW, "image-ask", saved_text(live))
    current = {"role": "user", "content": saved_text(live), "_row_id": ROW, "display_metadata": {"typed_ask": ask}}
    engine = engine_at()
    engine.begin_turn("image-context-retry", [current], user_message=PROMPT)
    selected = engine.select_context([{"role": "system", "content": "host"},
                                      {"role": "user", "content": copy.deepcopy(live), "_row_id": ROW}],
                                     conversation_messages=[current], incoming_message=current)
    assert selected[-1]["content"] == live


def test_typed_ask_that_differs_from_the_admitted_ask_still_stops(workspace, engine_at, tmp_path):
    _, _, database = workspace
    live, ask = with_context(PROMPT, image_at(tmp_path))
    message(database, ROW, "image-ask", saved_text(live))
    current = {"role": "user", "content": copy.deepcopy(live), "_row_id": ROW, "display_metadata": {"typed_ask": ask}}
    engine = engine_at()
    engine.begin_turn("image-context-changed", [current], user_message=PROMPT + " and also delete the old one")
    with pytest.raises(ContextEngineError, match="content-block boundary|changed the admitted user content"):
        engine.select_context([{"role": "system", "content": "host"}, copy.deepcopy(current)],
                              conversation_messages=[current], incoming_message=current)


@pytest.mark.parametrize("change", ["typed text", "image bytes", "image path"])
def test_a_real_change_to_an_image_ask_still_stops_the_turn(workspace, engine_at, tmp_path, change):
    _, _, database = workspace
    path = image_at(tmp_path)
    admitted, live = native_turn([path])
    if change == "typed text":
        live, _ = image_routing.build_native_content_parts(PROMPT + " and also delete the old one", [path])
    elif change == "image bytes":
        live, _ = image_routing.build_native_content_parts(PROMPT, [image_at(tmp_path, "other.png", PNG_BYTES + b"x")])
        live[0]["text"] = live[0]["text"].replace("other.png", "upload.png")
    else:
        admitted[0]["text"] = admitted[0]["text"].replace("upload.png", "elsewhere.png")
    with pytest.raises(ContextEngineError, match="changed the admitted user content"):
        run_turn(engine_at(), database, admitted, live, PROMPT + "\n[screenshot]")


@pytest.mark.parametrize("names", [["upload.png"], ["one.png", "two.png"]])
def test_native_image_turn_admitted_as_its_typed_text_alone(workspace, engine_at, tmp_path, names):
    # No plugin context was injected, so Hermes stamps no ``typed_ask``; only its image hints follow the text.
    _, _, database = workspace
    live, _ = image_routing.build_native_content_parts(PROMPT, [image_at(tmp_path, name) for name in names])
    selected = run_turn(engine_at(), database, PROMPT, live, saved_text(live))
    assert selected[-1]["content"] == live


def test_typed_text_that_differs_from_the_hinted_image_ask_still_stops(workspace, engine_at, tmp_path):
    _, _, database = workspace
    live, _ = image_routing.build_native_content_parts(PROMPT + " and also delete the old one", [image_at(tmp_path)])
    with pytest.raises(ContextEngineError, match="content-block boundary"):
        run_turn(engine_at(), database, PROMPT, live, saved_text(live))
