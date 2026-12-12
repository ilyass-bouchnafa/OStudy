import pytest

from src.generation import conversation_store as store


@pytest.fixture(autouse=True)
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "conversations.db")
    store.init_db()


def test_history_is_returned_in_chronological_order():
    store.append_message("t1", "human", "q1")
    store.append_message("t1", "ai", "r1")
    assert [m.content for m in store.get_history("t1")] == ["q1", "r1"]


def test_history_is_limited_to_last_turns():
    for i in range(4):
        store.append_message("t1", "human", f"q{i}")
        store.append_message("t1", "ai", f"r{i}")
    history = store.get_history("t1", max_turns=2)
    assert [m.content for m in history] == ["q2", "r2", "q3", "r3"]


def test_threads_are_isolated_and_cleared_independently():
    store.append_message("t1", "human", "a")
    store.append_message("t2", "human", "b")
    store.clear_thread("t1")
    assert store.get_history("t1") == []
    assert [m.content for m in store.get_history("t2")] == ["b"]


def test_thread_preview_is_the_first_question():
    store.append_message("t1", "human", "Qu'est-ce que le filtre median ?")
    store.append_message("t1", "ai", "Un filtre non lineaire.")
    store.append_message("t1", "human", "Bonjour")
    assert store.list_threads()[0]["preview"] == "Qu'est-ce que le filtre median ?"


def test_threads_are_listed_most_recent_first(monkeypatch):
    clock = iter([100.0, 200.0])
    monkeypatch.setattr(store.time, "time", lambda: next(clock))
    store.append_message("old", "human", "ancienne")
    store.append_message("new", "human", "recente")
    assert [t["thread_id"] for t in store.list_threads()] == ["new", "old"]


def test_history_order_does_not_depend_on_identical_timestamps(monkeypatch):
    # On Windows, question and answer written within the same millisecond
    monkeypatch.setattr(store.time, "time", lambda: 1000.0)
    for i in range(6):
        store.append_message("t1", "human" if i % 2 == 0 else "ai", f"m{i}")
    assert [m.content for m in store.get_history("t1", max_turns=2)] == ["m2", "m3", "m4", "m5"]


def test_default_history_window_is_three_turns():
    for i in range(5):
        store.append_message("t1", "human", f"q{i}")
        store.append_message("t1", "ai", f"r{i}")
    assert [m.content for m in store.get_history("t1")] == ["q2", "r2", "q3", "r3", "q4", "r4"]


def test_messages_have_ids_and_a_turn_can_be_deleted():
    ids = [store.append_message("t1", role, text) for role, text in
           (("human", "q1"), ("ai", "r1"), ("human", "q2"), ("ai", "r2"))]
    assert [m["id"] for m in store.get_messages("t1")] == ids

    assert store.delete_messages("t1", ids[:2]) == 2
    assert [m.content for m in store.get_history("t1")] == ["q2", "r2"]   # no longer sent to the LLM


def test_deleting_ignores_ids_of_another_thread():
    other = store.append_message("t2", "human", "a moi")
    assert store.delete_messages("t1", [other]) == 0
    assert [m["content"] for m in store.get_messages("t2")] == ["a moi"]


def test_both_modes_share_one_thread_that_is_deleted_and_cleared_as_a_whole():
    direct = store.append_message("t1", "human", "question directe", mode="direct")
    store.append_message("t1", "human", "question rag")
    assert store.delete_messages("t1", [direct]) == 1
    store.append_message("t1", "human", "autre", mode="direct")
    store.clear_thread("t1")
    assert store.get_messages("t1") == []


def test_rag_history_skips_direct_answers_but_direct_sees_everything():
    store.append_message("t1", "human", "q rag")
    store.append_message("t1", "ai", "r rag [TI.pdf, Page 3]")
    store.append_message("t1", "human", "q direct", mode="direct")
    store.append_message("t1", "ai", "r direct", mode="direct")
    assert [m.content for m in store.get_history("t1", modes=("rag",))] == ["q rag", "r rag [TI.pdf, Page 3]"]
    assert [m.content for m in store.get_history("t1")] == ["q rag", "r rag [TI.pdf, Page 3]", "q direct", "r direct"]


def test_answer_sources_and_flags_are_stored_for_display():
    source = {"file": "TI.pdf", "drive_id": "d1", "path": "S1/TI.pdf", "page": 3, "score": 2.5}
    store.append_message("t1", "human", "q")
    store.append_message("t1", "ai", "r [TI.pdf, Page 3]", sources=[source], unsourced=False)
    store.append_message("t1", "ai", "Je ne trouve pas", refused=True)
    _, answer, refusal = store.get_messages("t1")
    assert answer["sources"] == [source] and answer["mode"] == "rag" and not answer["refused"]
    assert refusal["refused"] and refusal["sources"] == []


def test_old_database_is_migrated_once_with_direct_messages_merged_in_order(tmp_path, monkeypatch):
    import sqlite3

    db = tmp_path / "old.db"
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE messages (id INTEGER PRIMARY KEY AUTOINCREMENT, thread_id TEXT NOT NULL, "
                     "role TEXT NOT NULL, content TEXT NOT NULL, created_at REAL NOT NULL)")
        conn.executemany("INSERT INTO messages (thread_id, role, content, created_at) VALUES (?, ?, ?, 0)",
                         [("t1", "human", "q rag"), ("t1", "ai", "r rag"),
                          ("direct:t1", "human", "q direct"), ("direct:t1", "ai", "r direct"),
                          ("direct:t2", "human", "commencee en direct")])
    monkeypatch.setattr(store, "DB_PATH", db)
    store.init_db()
    store.init_db()   # idempotent

    assert [(m["content"], m["mode"]) for m in store.get_messages("t1")] == [
        ("q rag", "rag"), ("r rag", "rag"), ("q direct", "direct"), ("r direct", "direct")]
    assert {t["thread_id"] for t in store.list_threads()} == {"t1", "t2"}
