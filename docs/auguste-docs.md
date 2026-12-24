# Auguste technical documentation

How the current code is organised.

## 1. Components

| Component | Location | Runs in | Role |
|---|---|---|---|
| Panel | `houdini/python/auguste_houdini/panel.py`, `widgets.py`, `settings_ui.py` | Houdini (PySide6, PySide2 fallback) | Chat, action list, approval cards, Stop, token counter, settings |
| Scene tools | `auguste_houdini/build.py`, `reads.py`, `extras.py` | Houdini main thread | `build_network`, `edit_network`, `inspect_nodes`, `verify`, `scene_summary`, `capture`, `annotate`, `run_job`, `run_python`, `undo` |
| Dispatch | `auguste_houdini/actions.py`, `bridge.py` | Houdini | Name → function; hops to the main thread with `hdefereval` |
| Tool declarations | `src/auguste/tools.py` | anywhere | The 11 schemas the model sees, and the approval rules |
| Subscription backend | `src/auguste/claude_code.py`, `mcp_endpoint.py` | Houdini worker thread + `claude` process | Default. Claude Code runs the loop and calls the tools over a local MCP endpoint |
| In-process loop | `src/auguste/agent.py`, `llm.py` | Houdini worker thread | API-key backend: Anthropic Messages API over `urllib`, streamed |
| Providers | `src/auguste/llm.py`, `llm_openai.py` | anywhere | one streamed model call: Anthropic API, or any OpenAI-compatible server; conversion to the loop's block format |
| Knowledge | `src/auguste/knowledge.py` | anywhere | `node_card` and docs pages, read from the docs corpus |
| RAG | `src/auguste/rag.py` | anywhere | keyword search over the example scenes and the docs; the context put in front of each request |
| Example export | `houdini/python/auguste_houdini/ingest.py` | hython, own process | turns each example hip into summaries and build_network specs |
| Docs builder | `src/auguste/docs/` | venv Python, optional hython | Installed help → Markdown pages and node cards |
| Settings | `src/auguste/config.py`, `paths.py` | anywhere | Per-user settings file and folders |
| Installer | `src/auguste/install.py` | venv Python | Writes the Houdini package file |

`src/auguste` uses the standard library only, so it imports inside Houdini without installing anything.

## 2. Request flow

1. The panel starts a worker thread and calls `agent.run(text)` on the backend chosen in Settings.
2. The backend calls `agent.request_block`: `rag.context` searches the user's examples, then node cards for the node types the request names, and puts them with a `<scene>` summary in front of the request. The loop does this, not the model: no model call, and it cannot be skipped.
3. The model answers with text and tool calls. Each call goes through `agent.run_tool`:
   - `tools.confirmation_reason` decides whether the user must approve (Python code, deletes, long or disk-writing jobs). A declined call never runs.
   - `node_card` and `rag_search` are answered locally; scene tools run on Houdini's main thread.
   - the result is serialised compactly and capped at 6,000 characters.
4. Events (`text`, `tool_start`, `tool_end`, `usage`, `done`) go back to the panel through a Qt signal.

With the subscription backend, step 3 happens inside Claude Code: it calls `tools/call` on the local MCP endpoint, which runs the same `run_tool`.

## 3. build_network spec

```json
{"parent": "/obj", "nodes": [{"type": "geo", "name": "rocks", "children": [
  {"type": "grid", "name": "ground", "parms": {"size": [10, 10]}},
  {"type": "scatter", "name": "points", "inputs": ["ground"], "parms": {"npts": 200}},
  {"type": "attribwrangle", "name": "scale", "inputs": ["points"], "code": "@pscale = 0.2;"}]}]}
```

- `parms` values: a scalar, a list for a parm tuple, `{"expr": "...", "language": "hscript"|"python"}`, or `{"keys": [[frame, value], ...]}`.
- `inputs`: source names in input order (siblings of the spec, existing nodes, or paths); `null` skips an input; `{"from": name, "output": 1}` picks another output; inside a subnet, `input1`..`input4` are the subnet's own inputs.
- `interface`: spare parms on a subnet, each driving child parms through channel references: `[{"name": "count", "type": "int", "default": 200, "range": [1, 2000], "drives": ["points/npts"]}]`. Refused on any other node, object nodes included. By default values are set directly on the nodes; a subnet with an interface is for a long chain that forms one reusable unit, or when the user asks for controls.
- Validation is done by building: all errors are collected, then everything created is destroyed if there is any error or on `dry_run`.
- Checks ignore the internals of locked assets: their warnings are not the user's to fix.

## 4. Examples and docs (RAG)

- The user drops `.hip`, `.hipnc` or `.hiplc` files in the examples folder, then **Reindex**. Default: `examples` inside Auguste's own folder (the `Auguste` folder in Houdini's packages, or the repo). Settings: **Choose...** picks another folder, **Open folder** shows it. `$AUGUSTE_EXAMPLES` overrides both.
- Reindex runs `hython ingest.py <folder>` as its own process: the open scene is not touched. A hip is exported again only when it is newer than its summary in `<folder>/.index/`.
- One entry per root network (`/obj`, `/stage`...): a one-line summary, the sticky notes and box labels, and a build_network spec with the changed parms only. The inside of locked assets is left out.
- Search is by keywords (SQLite FTS5). An example is used when it shares at least two words with the request, counting its file name, node types, summary and notes: a clear file name and a sticky note make an example findable.
- Node cards are added only for node types the request names word for word, four at most, and not for types an example already shows.
- `rag_tokens` (4,000 by default, 0 turns it off) caps what is added to a request.

## 5. Providers

- Chosen in Settings, never in code. Profiles: Claude subscription (Claude Code), Anthropic API, OpenAI, Gemini, Ollama, LM Studio, Custom. Each keeps its own model, endpoint, key, tool-calling switch and context size.
- **Claude account** (subscription profile): shows who is signed in to Claude Code, with **Sign in** / **Sign out**. They run `claude auth login` and `claude auth logout`, which act on Claude Code for the whole computer.
- `openai` covers every OpenAI-compatible server. **Test connection** reads the server's model list (no tokens used) and fills the Model field.
- Keys: system keyring when the `keyring` module is present, else the settings file; an empty key falls back to `ANTHROPIC_API_KEY` or `OPENAI_API_KEY`.
- **The model can call tools** off: for small local models. Auguste sends no tool schemas, asks for one JSON build_network spec, builds it, and allows one correction.

## 6. Install and first start

- Release: `python scripts/make_release.py` writes `dist/auguste-<version>.zip` holding `auguste.json` and the `Auguste` folder (`houdini/`, `src/auguste/`, an empty `examples/`). The user unzips it into the Houdini packages folder; `auguste.json` finds the folder next to it through `$HOUDINI_PACKAGE_PATH`.
- Development: `python -m auguste.install <packages folder>` writes a package file that points at the repo.
- When the panel opens and no docs corpus exists for the running Houdini version, it runs `hython -m auguste.docs build --enrich` in the background (about 15 seconds), once per session at most.
- Background commands (docs build, reindex, sign in and out) go through `auguste_houdini/background.py`.

## 7. Limits and logs

- Settings: max turns per request (25), max tokens per request (300,000), max context per prompt (150,000, in-process loop).
- Token count = input + output of every model call, cached input included.
- One line per model call is appended to `<user data>/auguste/logs/tokens.jsonl`.
- Settings live in `<user data>/auguste/settings.json`; the docs corpus in `<user data>/auguste/docs/<houdini version>/`.

## 8. Tests

- `pytest`: docs conversion, RAG search and context, the OpenAI-compatible adapter and profiles against a local fake server, agent loop with scripted replies, approval rules, stream parsing, MCP endpoint, Claude Code stream translation.
- `tests/hython/`: scene tools on real nodes, example export and search on fixture scenes built by the test, and the whole chain with a scripted model and an offscreen panel.
