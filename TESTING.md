# Hands-on testing guide

Four levels, from the bottom of the stack to the top. Each level tests one layer,
so when something breaks you know exactly where.

```
Level 4  Claude Code chat     → does the MODEL pick the right tools?
Level 3  MCP Inspector        → does the SERVER speak MCP correctly?   (no AI involved)
Level 2  sqlite3              → is the DATA really in the database?
Level 1  pytest               → does the CODE work?
```

Run every command from the project folder:

```bash
cd "/Users/saisuryagorrepati/Documents/Sai Surya /MCP project"
```

---

## Level 1: automated tests (pytest)

- [ ] Run all tests: `uv run pytest -v`. Expect **15 passed**.
- [ ] Run one file: `uv run pytest -v tests/test_storage.py`
- [ ] **Break something on purpose.** In `src/learning_tracker/storage.py`, find
      `STATUSES = ("todo", "in_progress", "done")` and delete `"done"`.
      Run the tests again. Which ones fail, and does the message tell you why?
      Put it back and confirm 15 pass again.

  *Lesson: a test is only useful if you've seen it fail.*

---

## Level 2: look inside the database (sqlite3)

Your real data lives in `~/.learning_tracker.db`.

- [ ] Open it: `sqlite3 ~/.learning_tracker.db`
- [ ] Inside, try:
  ```sql
  .headers on
  .mode column
  SELECT id, title, kind, tags, status FROM items;
  SELECT status, COUNT(*) FROM items GROUP BY status;
  .quit
  ```
- [ ] Use this after every Level 4 action to confirm Claude **really** changed the data,
      not just said it did.

---

## Level 3: MCP Inspector (test the server with no AI)

The Inspector is a browser UI that acts as an MCP **client**. You click; it sends the
JSON-RPC messages to your server and shows you the raw request and response.

This uses a **separate test database**, so you can't mess up your real data:

```bash
npx @modelcontextprotocol/inspector -e TRACKER_DB=$HOME/.learning_tracker_test.db \
  /Users/saisuryagorrepati/.local/bin/uv --directory "/Users/saisuryagorrepati/Documents/Sai Surya /MCP project" run learning-tracker
```

A browser tab opens. Click **Connect**.

### Handshake
- [ ] After connecting, find the `initialize` message in the history panel.
      What name and capabilities does your server report?

### Tools tab → List Tools
- [ ] You see 5 tools. Click `add_item`: the form fields come from your type hints,
      and the `kind` dropdown comes from the `Literal[...]` type.
- [ ] **add_item** with title `Test article`, tags `["mcp"]` → returns the item with `id: 1`.
- [ ] **add_item** with title `Test video`, kind `video` → `id: 2`.
- [ ] **list_items** with no filters → both items.
- [ ] **list_items** with status `done` → empty list `[]`.
- [ ] **search_items** with query `VIDEO` (capitals) → finds item 2 (search ignores case).
- [ ] **update_status** item_id `1`, status `done`, notes `it works` → status changed.

### Error cases (the most important part)
- [ ] **update_status** with item_id `999` → result is marked as an error with the text
      **"No item with id 999"**. This is exactly what Claude would read.
- [ ] **add_item** with an empty title `""` → error "Title must not be empty".
- [ ] **delete_item** item_id `2`, then **delete_item** `2` again → second one errors.

### Resources tab
- [ ] **List Resources** → `tracker://stats`. Read it: total, by_status, completion_pct.
- [ ] **Resource Templates** → `tracker://items/{item_id}`. Fill in `1` → item 1.

### Prompts tab
- [ ] **weekly_review** → the full text sent to the model, with your live stats inside.
- [ ] **study_plan** with topic `test` → your saved test items appear inside the prompt.
      This is what "prompts pull in real data" means.

---

## Level 4: Claude Code chat (test the model's decisions)

Now the AI is involved. Open a **new** Claude Code conversation in this project.
For each line, write down which tools Claude called. Check with sqlite3 afterwards.

| # | You say | Expected tool calls | ✔ |
|---|---|---|---|
| 1 | "Save the Anthropic post Building effective agents, tag it agents and llm" | `add_item` | |
| 2 | "Save the ReAct paper, tag it agents" | `add_item` with kind=`paper` | |
| 3 | "Save the Neo4j GraphAcademy fundamentals course, tag it graphs" | `add_item` with kind=`course` | |
| 4 | "I've started the agents post" | `search_items` → `update_status(in_progress)` | |
| 5 | "What am I working on?" | `list_items(status=in_progress)` | |
| 6 | "Finished it. Key idea: keep agents simple, prefer workflows" | `update_status(done, notes=...)` | |
| 7 | "What have I tagged agents?" | `list_items(tag=agents)` | |
| 8 | "Mark item 999 as done" | error → Claude explains or searches | |
| 9 | "Delete the Neo4j course" | `search_items` → `delete_item`, **asks you to confirm** | |
| 10 | `/learning-tracker:weekly_review` | prompt with your real stats | |
| 11 | `/learning-tracker:study_plan agents 3` | plan built from items 1 and 2 | |

### Tricky ones: see how the model handles ambiguity
- [ ] "I finished the agents one". There are two agents items. Does Claude ask which one, or guess?
- [ ] "Save that video on transformers". No title or URL. What does it do?
- [ ] "Mark the ReAct paper as complete". "complete" isn't a valid status. Does it map it to `done`?

When Claude picks the wrong tool, **don't fix Claude, fix your descriptions** in
`server.py`, restart the conversation, and try again. That loop is how real MCP servers
get good.

---

## Cleanup

- Remove the test database: `rm ~/.learning_tracker_test.db`
- Start your real tracker fresh: `rm ~/.learning_tracker.db`. It is recreated empty on next start.
