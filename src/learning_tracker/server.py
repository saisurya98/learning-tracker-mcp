"""MCP adapter: exposes storage.py to an LLM as tools, resources and prompts.

This file contains no SQL and no business logic. Each function:
  1. receives arguments the model (or app, or user) chose
  2. calls storage.py
  3. converts expected failures into ToolError, so the model reads a useful message

Rule of thumb:  tools = model decides,  resources = app decides,  prompts = user decides.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from functools import wraps
from pathlib import Path
from typing import Annotated, Any, Literal, TypeVar

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from learning_tracker.storage import ItemNotFound, Storage

# Literal types turn into "enum" in the JSON schema, so the model sees the allowed values.
Kind = Literal["article", "video", "course", "book", "paper", "repo"]
Status = Literal["todo", "in_progress", "done"]

F = TypeVar("F", bound=Callable[..., Any])


def _model_readable_errors(fn: F) -> F:
    """Turn expected storage errors into ToolError.

    Without this, the SDK treats any exception as a crash and the model only sees
    "Error executing tool update_status". With it, the model sees
    "No item with id 999" and can recover (e.g. by calling search_items).
    """

    @wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            return fn(*args, **kwargs)
        except (ItemNotFound, ValueError) as e:
            raise ToolError(str(e)) from e

    return wrapper  # type: ignore[return-value]


def create_server(db_path: str | Path) -> MCPServer:
    store = Storage(db_path)
    mcp = MCPServer(
        name="learning-tracker",
        instructions=(
            "Tracks articles, videos, courses, books, papers and repos the user wants to learn from. "
            "When the user refers to an item by name, call search_items first to find its id."
        ),
    )

    # ------------------------------------------------------------------ TOOLS
    # The model sees only: name, description (the docstring) and input schema
    # (built from the type hints). Writing these well is prompt engineering.

    @mcp.tool(annotations=ToolAnnotations(title="Add learning item", destructive_hint=False))
    @_model_readable_errors
    def add_item(
        title: Annotated[str, Field(description="Title of the resource")],
        url: Annotated[str | None, Field(description="Link to the resource, if any")] = None,
        kind: Annotated[Kind, Field(description="Type of resource")] = "article",
        tags: Annotated[list[str] | None, Field(description="Short lowercase topics, e.g. ['rag', 'llm']")] = None,
    ) -> dict[str, Any]:
        """Save a new thing the user wants to learn from. New items start with status 'todo'.
        Returns the saved item, including its id."""
        return store.add_item(title=title, url=url, kind=kind, tags=tags)

    @mcp.tool(annotations=ToolAnnotations(title="List learning items", read_only_hint=True))
    @_model_readable_errors
    def list_items(
        status: Annotated[Status | None, Field(description="Only items with this status")] = None,
        tag: Annotated[str | None, Field(description="Only items with this exact tag")] = None,
    ) -> list[dict[str, Any]]:
        """List saved learning items, most recently updated first. Both filters are optional."""
        return store.list_items(status=status, tag=tag)

    @mcp.tool(annotations=ToolAnnotations(title="Update item status", idempotent_hint=True))
    @_model_readable_errors
    def update_status(
        item_id: Annotated[int, Field(description="Id of the item (use search_items to find it)")],
        status: Annotated[Status, Field(description="New status")],
        notes: Annotated[
            str | None, Field(description="The user's takeaways. Replaces existing notes; omit to keep them.")
        ] = None,
    ) -> dict[str, Any]:
        """Change an item's status, e.g. when the user starts or finishes something.
        Record the user's key takeaways in notes when they share them."""
        return store.update_status(item_id=item_id, status=status, notes=notes)

    @mcp.tool(annotations=ToolAnnotations(title="Search learning items", read_only_hint=True))
    @_model_readable_errors
    def search_items(
        query: Annotated[str, Field(description="Text to look for in titles, notes, urls and tags")],
    ) -> list[dict[str, Any]]:
        """Find items by text (case-insensitive). Use this to get an item's id from its name."""
        return store.search_items(query)

    @mcp.tool(annotations=ToolAnnotations(title="Delete learning item", destructive_hint=True))
    @_model_readable_errors
    def delete_item(
        item_id: Annotated[int, Field(description="Id of the item to delete permanently")],
    ) -> dict[str, Any]:
        """Permanently delete an item. Only use when the user clearly asks to remove it.
        Returns the deleted item."""
        return store.delete_item(item_id)

    # -------------------------------------------------------------- RESOURCES
    # Read-only data addressed by URI. The app/user attaches these as context.

    @mcp.resource("tracker://stats", name="stats", mime_type="application/json")
    def stats_resource() -> str:
        """Totals, counts by status, completion percentage and top tags."""
        return json.dumps(store.stats(), indent=2)

    # {item_id} makes this a resource *template*: one URI pattern, many resources.
    @mcp.resource("tracker://items/{item_id}", name="item", mime_type="application/json")
    def item_resource(item_id: str) -> str:
        """A single learning item by id."""
        return json.dumps(store.get_item(int(item_id)), indent=2)

    # ---------------------------------------------------------------- PROMPTS
    # Templates the user picks from a menu (slash commands in Claude Code).

    @mcp.prompt(title="Weekly review")
    def weekly_review() -> str:
        """Review your learning progress with a coach, using your live stats."""
        stats = store.stats()
        in_progress = store.list_items(status="in_progress")
        return (
            "Act as my learning coach. Here is my learning tracker right now.\n\n"
            f"Stats:\n{json.dumps(stats, indent=2)}\n\n"
            f"In progress:\n{json.dumps(in_progress, indent=2)}\n\n"
            "Tell me what I've achieved, what I should finish next and why, "
            "and anything I seem to be neglecting. Keep it short and concrete."
        )

    @mcp.prompt(title="Study plan")
    def study_plan(topic: str, hours_per_week: str = "5") -> str:
        """Build a study plan for a topic from the items you've already saved."""
        items = store.search_items(topic)
        return (
            f"I want to learn about '{topic}' and can spend {hours_per_week} hours per week.\n\n"
            f"These are the items I've already saved on it:\n{json.dumps(items, indent=2)}\n\n"
            "Build a week-by-week plan that uses these items in a sensible order, skips what I've "
            "finished, and suggests what kind of resource is missing. If I have nothing saved, say so "
            "and suggest what to look for."
        )

    return mcp


def main() -> None:
    # Default DB lives in your home folder so it doesn't depend on where the host launches us from.
    db_path = os.environ.get("TRACKER_DB", str(Path.home() / ".learning_tracker.db"))
    # stdio transport: the host starts us as a child process and talks JSON-RPC over stdin/stdout.
    create_server(db_path).run(transport="stdio")


if __name__ == "__main__":
    main()
