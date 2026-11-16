# Auguste

An AI assistant that lives inside Houdini. Ask it in plain English to build, edit, debug or tidy a network, and it does the work in your open scene, in a panel next to your viewport.

- **It builds with nodes.** A whole network is created in one step from one description, as one undo. Code (VEX, Python) is used only where no node does the job.
- **It asks before anything risky.** Running Python, deleting nodes, saving, rendering and caching wait for your approval.
- **It learns from your scenes.** Drop your own hip files in a folder: Auguste starts from the one closest to your request and keeps its names and values.
- **It runs on what you already have.** By default your Claude subscription, through Claude Code: no API key, no per-token billing. An API key (Anthropic, OpenAI, Gemini) or a local model server (Ollama, LM Studio) works too.

> Status: developed and tested on Houdini 22.0 on macOS. Windows, Linux and Houdini 21.0 are expected to work and are not tested yet. Local model servers have only been run against a test server.

## Why not a Houdini MCP server?

An MCP server gives a chat application remote control of Houdini through a long list of small tools. It works, and it costs tokens on every model call. Auguste was built to do the same work for less.

| | General Houdini MCP server | Auguste |
|---|---|---|
| Tools the model must read | 216 in the one we measured, about 50,000 tokens of descriptions when they are all loaded | 11, about 2,300 tokens |
| Building a network | one call per node, parameter and wire, or a large batch call | one `build_network` call for the whole network; if anything in it is wrong, nothing is built and the errors come back together |
| What comes back | often raw values: points, attributes, parameter lists | counts, bounding boxes and error messages, capped in size |
| Houdini knowledge | the model's memory, or documentation searches that each cost a call | cards for the node types you name are added to the request before the model sees it |
| Your own setups | unknown to the model | your example scenes are searched first and the closest one is given as the starting point |
| Where it runs | a separate server and a separate chat window | inside Houdini, nothing else to start |

Measured on a Claude subscription, whole request, all model calls included:

| Request | Tokens |
|---|---|
| A terrain with a noisy heightfield | about 14,000 |
| The same, with a matching example scene in your folder | about 9,600 |
| A brick wall generator with six controls | about 25,000 |
| A 41-node train | about 75,000 |

### The examples and docs search (RAG)

Before each request reaches the model, Auguste searches two things on your machine:

1. **Your example scenes.** Each hip file you drop in the examples folder is summarised once into its node networks and the values you changed. When a request matches one, that network is given to the model as the starting point.
2. **Houdini's own help.** At first start, the help installed with your Houdini is converted into short cards, one per node type: its parameters and inputs. Cards for the node types your request names are added.

This happens before the model is called, so it costs no extra call, and it is capped (4,000 tokens by default). The search is by keywords and runs locally: nothing is uploaded to index your scenes, and no extra model is downloaded. Only the example that matches is sent to the model, with your request. Write your requests in English.

## How it works

```
Houdini
├─ Auguste panel (chat, action list, approvals, token counter)
├─ examples and docs search ──► added to each request
├─ 11 scene tools: build_network, edit_network, inspect_nodes, verify, ...
└─ the model, one of:
     Claude Code (your subscription) ◄──► local endpoint on 127.0.0.1
     Anthropic API, or any OpenAI-compatible server (OpenAI, Gemini, Ollama, LM Studio)
```

1. You type a request. Auguste adds a short summary of the scene, the closest example and the node cards.
2. The model answers with text and tool calls. Each call runs in Houdini as one undo step; risky ones show an approval card first.
3. Each build or edit comes back with its cook errors, warnings and geometry counts, and the model corrects what failed.

Everything runs inside Houdini's own Python, with the standard library only: no sidecar process to start, no packages to install into Houdini. With the Claude subscription, Claude Code runs the conversation and reaches the tools through an endpoint that only listens on your machine.

Technical documentation: [docs/auguste-docs.md](docs/auguste-docs.md).

## Requirements

- Houdini 21.0 or 22.0
- [Claude Code](https://claude.com/claude-code) for the Claude subscription (sign in from Auguste's Settings), or an API key, or a local model server

## Install

1. Download `auguste-<version>.zip` from the [latest release](https://github.com/cbo31/Auguste/releases/latest) (under **Assets**). The green **Code > Download ZIP** button gives the source code, which Houdini does not load.
2. Unzip it. You get two items: the file `auguste.json` and the folder `Auguste`.
3. Drag **both items** into your Houdini packages folder (create `packages` if it is missing; use `21.0` in the path for Houdini 21):
   - Windows: `C:\Users\USERNAME\Documents\houdini22.0\packages`
   - macOS: `/Users/USERNAME/Library/Preferences/houdini/22.0/packages`
   - Linux: `/home/USERNAME/houdini22.0/packages`
4. Restart Houdini. Add the **Auguste** shelf (the **+** at the end of the shelf tabs, **Shelves**) and click **Start Session**, or open the **Auguste** pane tab.

`auguste.json` must sit directly in `packages`, next to `Auguste`. If unzipping made a folder named `auguste-<version>`, move the two items out of it: Houdini does not look inside it, and Auguste does not appear.

The first start converts your Houdini's help into the docs Auguste reads (about 15 seconds, once per Houdini version).

## Update

Download the new zip and replace `auguste.json` and the `Auguste` folder in `packages`, then restart Houdini. Your settings are stored elsewhere and are kept.

Your example scenes are in `Auguste/examples` unless you chose another folder in Settings. Move that folder aside before replacing `Auguste` and put it back afterwards, or you lose them.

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
```

To publish a release, set the version in `pyproject.toml`, commit, then push a matching tag. GitHub builds the zip and attaches it to a new release ([release.yml](.github/workflows/release.yml)):

```bash
git tag v0.2.0 && git push origin v0.2.0
```

## License

See [LICENCE.md](LICENCE.md).
