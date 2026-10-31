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
    # Sous Windows, question et reponse ecrites dans la meme milliseconde
    monkeypatch.setattr(store.time, "time", lambda: 1000.0)
    for i in range(6):
        store.append_message("t1", "human" if i % 2 == 0 else "ai", f"m{i}")
    assert [m.content for m in store.get_history("t1", max_turns=2)] == ["m2", "m3", "m4", "m5"]


def test_default_history_window_is_three_turns():
    for i in range(5):
        store.append_message("t1", "human", f"q{i}")
        store.append_message("t1", "ai", f"r{i}")
    assert [m.content for m in store.get_history("t1")] == ["q2", "r2", "q3", "r3", "q4", "r4"]
