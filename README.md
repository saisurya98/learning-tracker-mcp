# Learning Tracker (MCP)

Track what you want to learn (articles, videos, papers, courses) just by talking to Claude.
No app to open. Claude saves and updates everything for you.

```
You:    "Save the ReAct paper, tag it agents."
Claude: calls add_item → "Saved as item #3."
```

## How it works

```
You → [ Host: Claude Code → Client: connector ] → Server: server.py → storage.py → SQLite
```

MCP has 3 layers:

| MCP layer | In this project | What it does |
|---|---|---|
| **Host** | Claude Code | The app you chat in. The model decides which tool to use. |
| **Client** | Connector built into Claude Code | Carries messages between Claude and the server |
| **Server** | `server.py` | Tells Claude which tools exist and runs them |

Behind the server, `storage.py` reads and writes the SQLite database. The database is not an MCP layer.

## What the server offers

**Tools** (Claude picks these):
`add_item`, `list_items`, `update_status`, `search_items`, `delete_item`

**Resources** (read-only data):
`tracker://stats`, `tracker://items/{id}`

**Prompts** (you pick these):
`/learning-tracker:weekly_review`, `/learning-tracker:study_plan agents 3`

## Files

| File | What it does |
|---|---|
| `src/learning_tracker/storage.py` | Saves and reads items in SQLite |
| `src/learning_tracker/server.py` | The MCP server |
| `tests/` | 15 automated tests |
| `.mcp.json` | Connects the server to Claude Code |

## Run it

```bash
uv sync              # install
uv run pytest        # run tests
```

Open Claude Code in this folder, approve `learning-tracker`, and start talking:

- "Save the Building Effective Agents post, tag it agents"
- "What am I working on?"
- "I finished it. Key idea: start simple"

Your data is saved in `~/.learning_tracker.db`.
