"""Tests the MCP layer through a real MCP client, connected in-process.

These go through the actual protocol (tools/list, tools/call, resources/read, prompts/get),
so they check what the model would really see.
"""

import json

import pytest
from mcp import Client

from learning_tracker.server import create_server

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def server(tmp_path):
    return create_server(tmp_path / "test.db")


async def test_lists_five_tools_with_schemas(server):
    async with Client(server) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
    assert set(tools) == {"add_item", "list_items", "update_status", "search_items", "delete_item"}
    # Literal types become enums the model can see
    kind_schema = tools["add_item"].input_schema["properties"]["kind"]
    assert "paper" in json.dumps(kind_schema)
    assert tools["delete_item"].annotations.destructive_hint is True
    assert tools["list_items"].annotations.read_only_hint is True


async def test_add_then_update_flow(server):
    async with Client(server) as client:
        added = await client.call_tool("add_item", {"title": "Building effective agents", "tags": ["agents"]})
        assert not added.is_error
        item_id = added.structured_content["id"]

        found = await client.call_tool("search_items", {"query": "agents"})
        assert found.structured_content["result"][0]["id"] == item_id

        done = await client.call_tool(
            "update_status", {"item_id": item_id, "status": "done", "notes": "keep agents simple"}
        )
        assert done.structured_content["status"] == "done"


async def test_expected_errors_are_readable_by_the_model(server):
    async with Client(server) as client:
        result = await client.call_tool("update_status", {"item_id": 999, "status": "done"})
    assert result.is_error
    assert "No item with id 999" in result.content[0].text


async def test_invalid_enum_is_rejected(server):
    async with Client(server) as client:
        result = await client.call_tool("add_item", {"title": "x", "kind": "podcast"})
    assert result.is_error


async def test_resources(server):
    async with Client(server) as client:
        await client.call_tool("add_item", {"title": "a", "tags": ["mcp"]})
        stats = await client.read_resource("tracker://stats")
        assert json.loads(stats.contents[0].text)["total"] == 1
        item = await client.read_resource("tracker://items/1")
        assert json.loads(item.contents[0].text)["title"] == "a"


async def test_prompts(server):
    async with Client(server) as client:
        await client.call_tool("add_item", {"title": "Neo4j course", "kind": "course", "tags": ["graphs"]})
        names = {p.name for p in (await client.list_prompts()).prompts}
        assert names == {"weekly_review", "study_plan"}
        plan = await client.get_prompt("study_plan", {"topic": "graphs", "hours_per_week": "3"})
        assert "Neo4j course" in plan.messages[0].content.text
