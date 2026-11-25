# Michael AI 1.1

An offline-first Python prototype for routing edge-security tasks, local
telemetry, camera frames, and forensic events through a small multi-agent
architecture.

> **Project status:** This repository is an active prototype. Several integrations
> are simulation-only or intentionally report `unavailable` until a real local
> provider is configured. It must not be treated as an emergency-response,
> access-control, or autonomous enforcement system.

## Features

- **Intent routing:** `CorpusCallosum` maps natural-language requests to
  registered local tools and agents.
- **Agent status:** Inspect the configured pillars and available handlers.
- **Local vision input:** Process an existing local image/video or camera device
  index with OpenCV and report frame metadata. YOLO inference is not currently
  configured.
- **CAN simulation:** Return clearly labelled simulated vehicle telemetry;
  hardware reads are not enabled.
- **Forensic vault:** Store evidence payloads with integrity metadata.
- **Relay control simulation:** Exercise relay-related workflows without claiming
  that physical hardware was activated.
- **Local telemetry:** Persist operational and cloud-ingestion telemetry in
  SQLite.
- **Optional local text generation:** Connect a separately configured local
  OpenAI-compatible llamafile endpoint. No model is selected by this project.

## Architecture

```text
CLI / API request
       |
       v
CorpusCallosum intent router
       |
       v
Frontal-lobe policy gate
       |
       +-- water meter provider
       +-- local camera / video
       +-- CAN ECU interceptor
       +-- relay controller
       +-- forensic vault
       `-- optional local text-generation client
```

The main implementation starts in [`main.py`](main.py). Routing and registration
live under [`corpus_callosum/`](corpus_callosum), while domain modules and
telemetry helpers live in [`agents/`](agents). Additional design notes are in
[`docs/architecture.md`](docs/architecture.md).

Relay actions pass through the frontal-lobe policy in
[`michael_ai/investigation_room/frontal_lobe.py`](michael_ai/investigation_room/frontal_lobe.py).
Read-only routes are allowed, but relay actions require approval from a trusted
callback before a handler is called. Request fields such as `hitl_approved`
cannot grant approval. Without a configured callback, approval is denied.

`create_hub(config, approver=callback)` assembles the default investigation-room telemetry,
frontal-lobe policy, HITL gate, and structured handlers. The structured
`hub.route(request)` interface accepts an `intent`, optional `target`, and
`context`; the legacy `hub.route_intent(prompt)` interface remains available for
CLI compatibility. The optional trusted callback receives a policy decision and
must return `True` only after independently obtaining human approval; it returns
`False` to reject. No human approval service is configured by default.

## Requirements

- Python 3.10 or newer
- `pip`
- Optional camera permissions for device-index input

## Quick start

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
```

Show the current agent registry:

```bash
python main.py --all-nodes
```

Route a recognized request:

```bash
python main.py "Check vehicle CAN bus status"
python main.py "Show perimeter camera status"
python main.py "Check water meter"
python main.py "Store an incident in the forensic vault"
```

The CLI returns JSON. Unconfigured integrations return explicit `unavailable`,
`simulation_only`, or error states instead of presenting placeholder values as
live data.

## Camera configuration

`CAMERA_SOURCE` accepts:

- a numeric camera device index, such as `0`;
- a path to an existing local image; or
- a path to an existing local video.

Example:

```bash
CAMERA_SOURCE=0 python main.py "Scan the north perimeter"
```

Network camera URLs are deliberately not opened by the current local vision
path. The output can report basic frame metadata, but model-based detection and
gait profiling remain unavailable until an approved model and inference pipeline
are explicitly integrated.

## Optional local text generation

Recognized requests always use registered local handlers first. A
`TextGenerationClient` can be supplied to `create_hub()` for unmatched requests.
The included `LlamafileClient` only permits HTTP connections to localhost or a
loopback address.

```bash
export LLAMAFILE_BASE_URL=http://127.0.0.1:8080/v1
export LLAMAFILE_MODEL=local-model
```

The model name and provider are deployment choices; the repository does not
select or download one.

## Telemetry API

Run the local FastAPI telemetry service:

```bash
python -m uvicorn cloud_command.api.command_center:app --reload
```

Endpoints:

- `GET /api/v1/status`
- `POST /api/v1/telemetry/ingest`
- `GET /docs` for the interactive OpenAPI interface

By default, telemetry is stored in `michael_telemetry.db`. Set
`MICHAEL_TELEMETRY_DB` to use another SQLite file. Ingestion is idempotent when
an `event_id` is supplied.

## Tests

Run the test suite with:

```bash
python -m pytest
```

Focused tests can be run with a file path, for example:

```bash
python -m pytest test_main.py test_telemetry_api.py
```

## Safety and data handling

- Review camera, dispatch, relay, vehicle, and evidence workflows before
  connecting real infrastructure.
- Current relay and CAN handlers are simulations; do not assume a command has
  affected physical equipment.
- Keep camera and telemetry access authorized, visible, and auditable.
- Do not store secrets in tracked files. Use environment variables and local
  configuration excluded by `.gitignore`.
- Treat automated detection as advisory and retain human review for consequential
  decisions.

## Docker services

[`docker-compose.yml`](docker-compose.yml) includes an optional Frigate service
definition. Frigate requires compatible hardware, a local `config/` directory,
and a reviewed camera configuration before use:

```bash
docker compose up -d
```

The Compose service is separate from the Python CLI and is not required for the
tests or basic routing flow.

---

Developed by Zano-Tech and Smart Properties.
