# ChatNess

**Public beta** · [Run the local demo](#try-it-locally) · [Integration guide](docs/integration.md) · [Rich replies](docs/rich-chat.md)

The local demo uses sample responses. A full deployment needs a compatible router, authentication and a model endpoint. Keep the demo on loopback. Review the [workspace isolation requirements](workspace/README.md) before enabling generated code. Please use synthetic examples in issue reports and remove private URLs, cookies, tokens, chat transcripts and attachments.

A self-hosted chat harness for a resident language model. ChatNess pairs a streaming conversation with a tool loop, a declarative rich interface and disposable Linux workspaces. The production integration uses Strata Router. A local demo lets you try the interface without an inference server or credentials.

![An interactive chart, a resource configurator, a checklist and a diagram rendered together](docs/demo-components.png)

## Try it locally

Use Python 3.11 or newer. From a fresh checkout, create and activate a virtual environment.

```sh
python -m venv .venv
# macOS or Linux
. .venv/bin/activate
# In PowerShell, use .\.venv\Scripts\Activate.ps1 instead
python -m pip install -r requirements.txt
python demo.py
```

Open [127.0.0.1:8765](http://127.0.0.1:8765/) and send `demo` for a chart, two sliders, a checklist and a diagram. Try `Quanto tempo serve per scaricare 100 GB a 100 Mbps?` for an interactive calculation. Send other text to try a simulated stream, Stop and history. Demo history is temporary and the service binds to loopback. Keep the demo private. It has no production authentication, live model, web search or VM execution.

### Try automatic replies

Send `Vendite: gennaio 100, febbraio 135, marzo 80, aprile 170. Come vanno?` and switch between a line graph and bars. Try `Posso scegliere da 2 a 8 core e da 4 a 16 GB di RAM. Mi aiuti a decidere?` and change a slider before inserting the result into the composer.

The demo simulates the choice of tool for these input shapes. It runs the actual series calculations, validation and interface locally. In a connected deployment the model chooses when to use a tool. See [automatic presentation](docs/rich-chat.md#how-automatic-presentation-works) for more examples and limits.

## What the full integration does

| In the conversation | Under the hood |
| --- | --- |
| Start a task, close the tab, then resume | A server-owned turn streams NDJSON, saves progress to SQLite and supports explicit cancellation. A gateway restart can interrupt an active turn. |
| Ask for current information or compare products | The planner can search SearXNG, read and find passages, follow links, compare publishers, calculate and revise. Source cards distinguish search excerpts from opened pages. |
| Describe data, a process or work to organize | The model can choose a chart, filterable table, checklist, form or diagram automatically. The server validates a versioned JSON component tree. The client renders known controls and retains a readable text fallback. Editing a control does not generate another model request. |
| Create or revise a file | A disposable KVM guest receives the selected inputs and approved public sources. Results have private downloads and expire after 24 hours of workspace inactivity. |
| Inspect an image or video | A vision profile can examine images. A guest samples a video into a timestamped contact sheet with up to 16 frames. The sheet can miss events between frames. |
| Work on a draft | Canvas, code blocks, document previews and export tools live beside the conversation. |
| Choose your context | Explicit account preferences can be edited and cleared. In-app reminders surface a prompt for the user to confirm. They do not execute external actions automatically. |

## Development map

- [Gateway, storage and deployment](docs/integration.md) covers the Strata contract, service boundaries, retention and smoke tests.
- [Web research](docs/research.md) covers provider configuration, effort budgets, verification and the optional cache.
- [Rich replies](docs/rich-chat.md) explains the protocol, validation and progressive fallback.
- [Workspace build](workspace/README.md) contains the Debian guest build, tool inventory and isolation checks.

The UI in `studio/` ships as static JS and CSS. `studio_api.py` coordinates jobs. `studio_prompts.py` defines the writing and research policies. The browser does not need a frontend build or an external CDN.

## Run the checks

```sh
python -m compileall -q gateway.py managed_keys.py public_login.py studio_*.py workspace search
python -m unittest discover -p 'test_*.py' -q
```

Most checks use temporary databases, mock transports and deterministic fixtures. The separate `integration/` test needs a matching Router source tree. Running the local test suite does not start a GPU, a browser or a VM. Validate real providers, storage isolation and browser reconnection on a staging installation before rollout.

## Distribution

The repository includes application source, tests, static assets and build recipes. Supply your own Router, inference services, identities, guest image and secrets. Keep databases, generated files, environment files, model weights and deployment credentials outside the checkout.

The local notices under `studio/` cover Marked, DOMPurify, remend, highlight.js, KaTeX, regenerator-runtime and DM Sans. Preserve these files when repackaging the browser bundle. No project-wide redistribution license has been assigned.
