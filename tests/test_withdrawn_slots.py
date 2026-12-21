"""Withdrawn messages keep their slot, so the summary tree can always merge across them."""
import sqlite3

import pytest
from optchat_engine.config import Settings
from optchat_engine.store import Store, WITHDRAWN
from test_identity_recovery import SESSION, message, store_at, workspace

EAGER = Settings(compression_policy="eager",chunk_limit="bytes")


def fill(store, count):
    for i in range(count):
        store.append(f"message:{i}","user",f"text {i}")


def settle(store, seen=None):
    """Build every queued summary; a merge is written as M(<its source>)."""
    while (job := store.ready_job()) is not None:
        start,n,source,kind = job
        if seen is not None and n > 1:
            seen.append((start,n,source))
        store.save_node(start,n,source if n == 1 or "\n" not in source else f"M({start}+{n})",{})


@pytest.fixture
def store(tmp_path):
    store = Store(tmp_path,SESSION,128000,EAGER)
    yield store
    store.close()


def test_scattered_withdrawals_leave_one_mergeable_tree(store):
    fill(store,64)
    settle(store)
    store.reconcile_active([i for i in range(64) if i % 5])
    settle(store)
    store.fit(limit=1)
    assert store.parts() == [(0,64)]


def test_merging_with_a_withdrawn_neighbour_copies_the_other_line(store):
    fill(store,4)
    settle(store)
    store.reconcile_active([0,2,3])
    assert store.node(0,2) is None
    assert store.ready_job() == (0,2,"user: text 0",None)
    assert store.zoom(1,1)["text"] == "text 1"


def test_summaries_containing_withdrawn_text_are_rebuilt_and_return_when_restored(store):
    fill(store,4)
    for i in range(4):
        store.save_node(i,1,f"line {i}",{})
    store.save_node(0,2,"mentions line 1",{})
    store.save_node(2,2,"later pair",{})
    store.save_node(0,4,"all, with line 1",{})
    store.reconcile_active([0,2,3])
    seen = []
    settle(store,seen)
    assert "line 1" not in store.render()
    assert seen == [(0,2,"line 0"),(0,4,"line 0\nlater pair")]
    store.reconcile_active([0,1,2,3])
    assert store.node(0,2) == "mentions line 1"
    assert store.node(0,4) == "all, with line 1"


def test_history_before_the_current_ask_shows_no_marker(workspace):
    root,home,db = workspace
    for i in range(1,4):
        message(db,i,f"m{i}",f"Message {i}")
    store = store_at(root,EAGER)
    try:
        store.sync_hermes(home,SESSION)
        store.sync_hermes(home,SESSION,before_row=3)
        settle(store)
        assert "Message 2" in store.render()
        assert "Message 3" not in store.render() and WITHDRAWN not in store.render()
        store.sync_hermes(home,SESSION)
        settle(store)
        assert "Message 3" in store.render()
    finally:
        store.close()


def test_retried_message_leaves_no_permanent_gap(workspace):
    root,home,db = workspace
    for i in range(1,5):
        message(db,i,f"m{i}",f"Message {i}",active=int(i != 3))
    store = store_at(root,EAGER)
    try:
        db.execute("UPDATE messages SET active=1 WHERE id=3")
        db.commit()
        store.sync_hermes(home,SESSION)
        db.execute("UPDATE messages SET active=0 WHERE id=3")
        db.commit()
        store.sync_hermes(home,SESSION)
        settle(store)
        store.fit(limit=1)
        assert store.parts() == [(0,4)]
        assert store.search("Message 3") == []
    finally:
        store.close()


def test_summary_written_while_its_message_is_withdrawn_is_discarded(store):
    fill(store,4)
    settle(store)
    state = store.state(0,4)
    store.reconcile_active([0,2,3])
    assert store.save_node(0,4,"stale, has text 1",{},state) is False
    assert store.node(0,4) is None
    settle(store)
    assert store.node(0,4) == "M(0+4)"


def test_archive_from_before_slots_is_upgraded_on_open(tmp_path):
    store = Store(tmp_path,SESSION,128000,EAGER)
    fill(store,16)
    settle(store)
    path = store.root/"chat.db"
    store.close()
    with sqlite3.connect(path) as db:
        db.executescript("""DROP TABLE gaps; DROP TABLE revised_nodes;
            DELETE FROM active_events WHERE event IN (3,8); DELETE FROM event_order WHERE event IN (3,8);
            DELETE FROM active_units WHERE id IN (3,8); DELETE FROM unit_order WHERE id IN (3,8);
            DELETE FROM view; INSERT INTO view VALUES (0,2),(2,1),(4,4),(9,1),(10,2),(12,4);""")
    db.close()
    store = Store(tmp_path,SESSION,128000,EAGER)
    try:
        assert store.withdrawn() == {3,8}
        store.prepare(store.count(),next_message=True)
        settle(store)
        store.fit(limit=1)
        assert store.parts() == [(0,16)]
    finally:
        store.close()


def test_a_heavily_retried_history_still_fits_its_budget(tmp_path):
    settings = Settings(compression_policy="eager",chunk_limit="bytes",node_bytes=256,view_bytes=2400)
    store = Store(tmp_path,SESSION,2400,settings)
    try:
        for i in range(512):
            store.append(f"message:{i}","user",f"{i} "+"x"*200)
        def build():
            while (job := store.ready_job()) is not None:
                store.save_node(job[0],job[1],f"{job[0]} "+"s"*200,{})
        build()
        store.reconcile_active([i for i in range(512) if i % 16 != 7])
        store.prepare(store.count(),next_message=True)
        build()
        store.prepare(store.count(),next_message=True)
        assert len(store.render().encode()) <= store.byte_budget
    finally:
        store.close()
