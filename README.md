# Auguste

An AI assistant inside Houdini. Ask it in plain language to build, edit, debug or tidy a network, and it does the work in your live scene. Anything risky (running code, deleting nodes, saving, rendering, caching) waits for your approval.

Auguste runs on the **Claude subscription you already have**, through Claude Code: no API key, no per-token billing. An Anthropic API key works too. Other providers and local models are planned.

> Status: step 2 of the rebuild. Compact tools, chat panel, subscription and API backends. RAG over your own scenes is next.

## How it works

```
Houdini
├─ Auguste panel (PySide)
├─ scene tools: build_network, edit_network, inspect_nodes, verify, ...   (main thread)
└─ local MCP endpoint, 127.0.0.1 ◄── Claude Code (`claude -p`, your subscription)
                                      or: in-process loop ──► Anthropic API (API key)
```

- **11 compact tools** instead of hundreds: about 1,400 tokens of tool schemas per turn. A whole network is built from one declarative spec, as one undo step; an invalid spec builds nothing and comes back with suggested fixes.
- **Compact results**: counts, bounding boxes and error messages, never raw geometry.
- **A local docs corpus** built from your installed Houdini help: one Markdown page per help page and one short card per node type.
- Everything runs inside Houdini. No sidecar, no extra Python packages in Houdini.

Design decisions: [docs/adr/](docs/adr/). Technical documentation: [docs/auguste-docs.md](docs/auguste-docs.md).

## Requirements

- Houdini 21.0 or 22.0
- [Claude Code](https://claude.com/claude-code) for the Claude subscription (sign in from Auguste's Settings), or an API key, or a local model server

## Install

1. Download `auguste-<version>.zip` and unzip it into your Houdini packages folder (create `packages` if it is missing). Both `auguste.json` and the `Auguste` folder go there:
   - Windows: `C:\Users\USERNAME\Documents\houdini22.0\packages`
   - macOS: `/Users/USERNAME/Library/Preferences/houdini/22.0/packages`
   - Linux: `/home/USERNAME/houdini22.0/packages`
2. Restart Houdini. Add the **Auguste** shelf (the **+** at the end of the shelf tabs, **Shelves**) and click **Start Session**, or open the **Auguste** pane tab.

The first start converts your Houdini's help into the docs Auguste reads (about 15 seconds, once per Houdini version).

## Usage

- Type a request; the answer streams in. Each action shows as a line you can expand.
- **Stop** interrupts the run. **＋** starts a new session with an empty context. The header shows the tokens used.
- **⚙ Settings**: provider (Claude subscription, Anthropic API, OpenAI, Gemini, or a local server such as Ollama or LM Studio), model, key, turn limit, token limit per request. **Test connection** lists the server's models. For a small local model, untick **The model can call tools**.
- **Example scenes**: in Settings, **Open folder**, drop your own hip files there, then **Reindex**. Auguste starts from the example closest to your request and keeps its names and values. Give the files clear names and leave sticky notes in them: that is what the search reads.
- Every tool call is one undo step in Houdini.

## Development

```bash
python -m venv .venv && source .venv/bin/activate && pip install -e '.[dev]'
python -m auguste.install ~/Library/Preferences/houdini/22.0/packages   # Houdini uses this repo directly
python scripts/make_release.py                            # dist/auguste-<version>.zip, the drop-in release
pytest                                                    # logic, no Houdini needed
hython tests/hython/test_actions.py                       # scene tools
QT_QPA_PLATFORM=offscreen hython tests/hython/test_end_to_end.py
hython scripts/demo.py "create a geo called terrain with a noisy heightfield"   # real run, prints tokens
```

Tasks are tracked with [Backlog.md](https://backlog.md) (`backlog task list`).

## License

See [LICENCE.md](LICENCE.md).
