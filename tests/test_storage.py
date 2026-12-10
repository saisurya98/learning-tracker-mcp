import pytest

from learning_tracker.storage import ItemNotFound, Storage


@pytest.fixture
def store():
    s = Storage(":memory:")  # in-memory DB: fast, isolated per test
    yield s
    s.close()


def test_add_and_get(store):
    item = store.add_item("Building effective agents", url="https://anthropic.com", tags=["Agents", "llm", "agents"])
    assert item["id"] == 1
    assert item["status"] == "todo"
    assert item["tags"] == ["agents", "llm"]  # normalized + de-duplicated
    assert store.get_item(1) == item


def test_invalid_kind_and_empty_title(store):
    with pytest.raises(ValueError, match="kind"):
        store.add_item("x", kind="podcast")
    with pytest.raises(ValueError, match="Title"):
        store.add_item("   ")


def test_list_filters(store):
    a = store.add_item("RAG eval paper", kind="paper", tags=["rag"])
    store.add_item("Neo4j course", kind="course", tags=["graphs"])
    store.update_status(a["id"], "in_progress")

    assert [i["title"] for i in store.list_items(status="in_progress")] == ["RAG eval paper"]
    assert [i["title"] for i in store.list_items(tag="graphs")] == ["Neo4j course"]
    assert len(store.list_items()) == 2
    with pytest.raises(ValueError, match="status"):
        store.list_items(status="finished")


def test_tag_filter_is_exact_not_substring(store):
    store.add_item("A", tags=["llm"])
    store.add_item("B", tags=["llmops"])
    assert [i["title"] for i in store.list_items(tag="llm")] == ["A"]


def test_update_status_with_notes(store):
    item = store.add_item("Agents post")
    updated = store.update_status(item["id"], "done", notes="Keep agents simple")
    assert updated["status"] == "done"
    assert updated["notes"] == "Keep agents simple"
    # notes=None leaves existing notes alone
    assert store.update_status(item["id"], "in_progress")["notes"] == "Keep agents simple"


def test_missing_item_errors(store):
    with pytest.raises(ItemNotFound, match="999"):
        store.update_status(999, "done")
    with pytest.raises(ItemNotFound):
        store.delete_item(999)


def test_search(store):
    store.add_item("RAG evaluation", tags=["rag"])
    store.add_item("Agents talk", kind="video")
    store.update_status(2, "done", notes="tool use matters")
    assert [i["title"] for i in store.search_items("rag")] == ["RAG evaluation"]
    assert [i["title"] for i in store.search_items("TOOL USE")] == ["Agents talk"]


def test_delete(store):
    item = store.add_item("temp")
    assert store.delete_item(item["id"])["title"] == "temp"
    assert store.list_items() == []


def test_stats(store):
    assert store.stats()["completion_pct"] == 0.0  # empty DB doesn't divide by zero
    store.add_item("a", tags=["mcp", "llm"])
    store.add_item("b", tags=["mcp"])
    store.update_status(1, "done")
    s = store.stats()
    assert s["total"] == 2
    assert s["by_status"] == {"todo": 1, "in_progress": 0, "done": 1}
    assert s["completion_pct"] == 50.0
    assert s["top_tags"][0] == {"tag": "mcp", "count": 2}
