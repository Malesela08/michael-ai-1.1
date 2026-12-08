# Michael AI 1.1

A prototype for an offline-first edge system and a separate cloud command
centre, with local security routing, telemetry, and cloud arrival processing.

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
- **Offline-first event routing:** Keep a bounded incident timeline, dispatch
  local event subscribers, and queue eligible warning/critical events for
  caller-managed cloud sync.
- **Chambered Dispatch Room:** Prepare validated incident and evidence-reference
  payloads for police, owners, and security companies without sending them.
- **Parietal Lobe Spatial Room:** Track caller-supplied zone, property, and
  vehicle positions and attach situational snapshots to chambered incidents.
- **Optional local text generation:** Connect a separately configured local
  OpenAI-compatible llamafile endpoint. No model is selected by this project.

## Architecture

![Michael AI edge and Michael AI 1.1 cloud architecture](docs/assets/michael-ai-1.1-architecture.svg)

The intended split is **Michael AI (Edge)**, targeting 95% offline local
operation on home and vehicle nodes, and **Michael AI 1.1 (Cloud)**, targeting
5% online cloud intelligence and coordination. These percentages are design
goals, not measured results.

The edge design targets Jetson Nano nodes, sensors, OBD-II, and local
cortex/controllers. The cloud design includes a website client concierge,
asynchronous arrival triage and receipts, remote dispatch, and seven-day chat
auto-deletion as a POPIA-related privacy requirement. The repository currently
implements a prototype cortex, telemetry sync, arrival queue, receipts, and
advisory triage; Jetson deployment, OBD-II and physical controller integrations,
the concierge, external dispatch, and chat auto-deletion are not established
here. Seven-day deletion alone would not establish POPIA compliance.

### Email verification

The cloud API exposes `POST /auth/otp/request` with `{"email": "user@example.com"}`
and `POST /auth/otp/verify` with `{"email": "user@example.com", "otp": "000000"}`.
Codes expire after 10 minutes, can be used once, and lock after five failed
attempts. Resending is limited to once per 60 seconds; attempts carry over
to replacement codes until expiration. Configure the SMTP and independent
`AUTH_OTP_HASH_SECRET` values described in `.env.example`, and protect the
SQLite database specified by `AUTH_OTP_DB_PATH`. SMTP uses authenticated
STARTTLS. Changing the secret invalidates outstanding codes.

Verification records are not accounts or login sessions and do not authorize
access. Before exposing the API publicly, add infrastructure-level per-client
rate limits and email-abuse controls, and serve it over HTTPS. SMTP delivery
failure rolls back the new code; timeouts can still deliver an unusable email.

### Passwordless device trust

Devices authenticate with hardware identity, never passwords. The
[`device_trust`](device_trust) package derives a SHA-256 footprint from stable
identifiers (`/etc/machine-id`, DMI/board serials, Raspberry Pi/device-tree
serials, the primary physical NIC, and Android/Termux `getprop` serials) and
keeps an Ed25519 key locally (mode 0600). Enrollment sends only `device_id`,
`footprint_hash` and `public_key`:

- `POST /auth/device/enroll` creates a `pending` device; it is never trusted.
- `POST /auth/device/approve` and `POST /auth/device/revoke` take
  `{"device_id", "email", "otp"}`; the email must be listed in
  `DEVICE_TRUST_APPROVER_EMAILS` and the `auth_otp` code is consumed once.
  Revocation is immediate and permanent for that `device_id`.
- Protected routes use `require_trusted_device`: the device must be `approved`,
  the footprint must match the enrolled one, and the request must carry a fresh
  (60s) timestamp and unused nonce signed over method, path, query and body
  (`device_trust.signed_headers`). Failures return `403 DEVICE_NOT_TRUSTED`.
  `GET /auth/device/whoami` demonstrates this.

A middleware rejects any password field (`password`, `new_password`,
`confirm_password`, `password_hash`, ...) or `/auth/password*` route with
`403 PASSWORD_AUTH_DISABLED`, and no password endpoints exist. A footprint is
an identifier an attacker with root on the same hardware can read, so it
complements, and does not replace, protecting the device key file. Existing
edge endpoints still use `MICHAEL_EDGE_API_KEY` bearer auth; migrating them to
device trust is a separate step.

The offline [`ChamberedDispatchRoom`](michael_ai/dispatch_room.py) accepts a
non-empty JSON-serializable incident dictionary (including arrival messages),
a non-empty list of unique recipients (`police`, `owner`, or
`security_company`), and optional file metadata dictionaries containing a
non-empty `file_reference` or `evidence_file` (as returned by the forensic
vault). `chamber()` returns independent snapshots with `status="chambered"`
and `ready_to_fire=True` for each recipient. These states mean preparation only,
not delivery or authorization. File references are not opened or verified;
payloads are returned in memory and are not persisted by the room.
`fire()` always reports `blocked`: `live_fire` is forced to `False`, even
when `True` is requested. No live connector is implemented. The room does not
send SMS or make external calls.

The separate legacy [`sentinel.py`](src/core/logic/sentinel.py) sends SMS
independently of the dispatch room. Set `MICHAEL_SENTINEL_SMS_NUMBER` to an
E.164 number (for example, `+27123456789`) and configure the desired providers
in the process environment as shown in `.env.example`. It tries SMS Gateway
for Android (SMSGate), textbee.dev, Termux:API, Gammu, then Twilio, stopping
at the first accepted request. Unconfigured cloud providers are skipped;
Termux requires SMS permissions and Gammu requires an installed, configured
modem. SMSGate defaults to the cloud endpoint; a local gateway requires an
HTTPS proxy and its full send endpoint as `SMSGATE_URL`. textbee uses the
account's default device. The sentinel also requires a compatible SDR setup.
Acceptance does not confirm delivery. If every provider fails, the sentinel
stops. A timeout or other ambiguous failure can still result in delivery, so
fallback may send duplicate messages and incur charges. No live external call
connector is implemented.

The cloud app's public `/contact` page provides WhatsApp, phone, and SMS links
using `MICHAEL_BUSINESS_PHONE_NUMBER` in E.164 format (for example,
`+27123456789`). Configure this public number in the cloud app's process
environment and serve the page over HTTPS. Missing or invalid configuration
returns HTTP 503 rather than displaying broken links. The links open the
visitor's apps; they do not send messages or place calls automatically, and
carrier or provider charges may apply. The business number is independent of
the sentinel's SMS recipient.

[`ParietalLobeSpatialRoom`](michael_ai/parietal_lobe.py) keeps the latest
caller-supplied latitude/longitude position for each `zone`, `property`, or
`vehicle` in memory. `update_position(kind, entity_id, latitude, longitude)`
also accepts optional `zone`, `property_id`, and JSON-serializable `context`;
`situational_context()` returns an independent snapshot. Zone and property
associations are supplied by the caller, not inferred or verified from
coordinates. Updates replace previous records; there is no persistence,
automatic sensor ingestion, expiry, geofencing, or position history.
`chamber_incident(incident, recipients, files, spatial_entities=[(kind, id)])`
adds snapshots of only the explicitly selected entities to each offline payload;
by default no spatial positions are included. Unknown entities are rejected.
Its `fire()` uses the same blocked dispatch gate; even `live_fire=True` cannot
send external alerts.

[`CrewAIDispatchWorkflow`](michael_ai/frontal_lobe_crew.py) routes
`dispatch.prepare` through the frontal-lobe policy and trusted HITL gate
before invoking a CrewAI planner and the parietal room. Supply a crew created
with `create_dispatch_crew(llm)` using an explicitly configured model, and
optionally a populated `ParietalLobeSpatialRoom`, policy, and trusted approver.
`prepare(incident, recipients, files, spatial_entities=[(kind, id)])` returns
the policy result and, if allowed, the plan and validated chambered packets.
The planner receives only counts, not incident details, evidence, recipients,
or positions. Its structured plan must contain the two prescribed preparation
steps in order; it cannot choose recipients, approve actions, or fire packets.
Model errors and invalid plans are raised rather than silently bypassing the
planner. Spatial selection and recipient/evidence validation remain enforced
by the existing rooms. Configure the model and its endpoint deliberately;
this integration does not itself guarantee that the model runs locally.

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

Alternatively, `bash install_deps.sh` creates `venv/` if needed and installs
the same requirements into it.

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
- `POST /api/v1/arrival/messages`
- `GET /docs` for the interactive OpenAPI interface

By default, telemetry is stored in `michael_telemetry.db`. Set
`MICHAEL_TELEMETRY_DB` to use another SQLite file. Ingestion is idempotent when
an `event_id` is supplied.

### Arrival room and CrewAI review

The arrival endpoint accepts `message_id`, ISO timestamp `timestamp`, `sender`,
`type`, and a JSON object `data`. Optional `offline_queued` defaults to false;
`execution_mode` is `immediate` by default or can be `pending`, and `direction`
defaults to `incoming` or can be `outgoing`. It commits the
message and returns `status: received`, the matching `message_id`, and a stable
`room_receipt_id`. Reuse of an ID with different content returns HTTP 409.
Existing telemetry ingestion also enters the arrival queue. Edge sync retains
its local record until it receives a matching receipt.

For edge sync, `MICHAEL_CLOUD_URL` must be set to the cloud base URL.
Remote URLs require HTTPS unless
`MICHAEL_ALLOW_INSECURE_HTTP=true` is explicitly set; use that override only
for trusted test networks. Set `MICHAEL_EDGE_API_KEY` to the same secret on
the edge and cloud; both ingestion endpoints reject requests without a matching
bearer token. The default transport does not
follow redirects. Sync retries failed requests and invalid receipts with
exponential backoff; after retry exhaustion, the local row remains queued
for a later sync attempt.

Telemetry confidence must be finite and between 0 and 1; identifiers and
other fields have length limits and unexpected fields are rejected. The
optional `event_id` and `event_timestamp` remain optional for existing API
callers, though edge sync supplies both for reliable idempotency. Existing
status strings and the `execution_mode` and `direction` fields remain supported.

Rules flag alert/urgent/critical statuses and event types containing `hijack`,
`security`, `safety`, `perimeter_breach`, `intrusion`, `emergency`, `fire`,
`medical`, `assault`, `jamming`, `panic`, or `distress` as urgent. Urgent immediate messages are written to the
SQLite `blackbox_fast_lane` table in the intake transaction. Urgent pending
messages remain pending; no automatic readiness transition is configured.
The existing `CorpusCallosumBridge.read_fast_lane(after_sequence, db_path)`
reads this stream in sequence for a consumer. This is a durable queue, not a
tamper-proof or immutable audit log, and does not itself dispatch alerts or
control devices.

The same transaction places each message in `department_queue`. The exact event
types `security_alert`, `intrusion_detected`, `hijack_attempt`, `jamming_detected`,
`panic_trigger`, and `distress_alert` route to `security_emergency`;
`property_telemetry`, `smart_home_event`, `estate_alert`, and `pothole_report`
route to `property_smart_homes`; `vehicle_telemetry`, `anti_hijack_event`,
`fleet_ping`, `anpr_detection`, and `speed_event` route to `mobility_vehicles`;
`infrastructure_alert`, `water_meter_telemetry`, `substation_event`, and
`cable_theft_alert` route to `infrastructure_utilities`. Unmatched types route
to `command_routine_sync`. Routing uses event type, not file extension, because
extensions are shared across departments. Pass file references in `data`; this
system does not open or transfer file contents. Queueing is local only; no
external delivery or approval service is implemented.

Cloud-side callers can use `CorpusCallosumBridge.queue_outgoing(message)` with
the arrival payload to enqueue outgoing communications. Existing local
`route_message` calls are not automatically intercepted, so offline reflex
routing does not wait for the cloud queue.

Start the separate review worker against the same `MICHAEL_TELEMETRY_DB`:

```bash
python -m cloud_command.api.triage_worker
```

Configure `MICHAEL_CREW_PROVIDER`, `MICHAEL_CREW_MODEL`, and
`MICHAEL_CREW_BASE_URL` to enable CrewAI. For example, an already installed
local Ollama model can be used with provider `ollama` and base URL
`http://localhost:11434`; choose and configure the model separately. The worker
sends only event type and status to the configured endpoint, disables CrewAI
telemetry and tracing, and can escalate but cannot downgrade rule-flagged
events. If configuration, the provider, or structured output fails, the worker
logs the failure and records the rule fallback as the completed review; it does
not automatically retry that review. The worker must be run separately and
supervised. Receipt and rule-based fast-lane recording do not depend on it.

The API itself has no transport security; use a trusted HTTPS proxy and do not
expose other endpoints to untrusted networks. Review its data-handling policies before
configuring any remote model. None of these paths is an emergency dispatch system.

Using `pyrtlsdr` with RTL-SDR hardware also requires the native `librtlsdr`
system library (for example, `librtlsdr0` on Debian/Ubuntu).

## Tests

Run the test suite with:

```bash
python -m pytest
```

Tests use the real FastAPI and Pydantic packages declared in `requirements.txt`;
they no longer globally replace those packages with offline mocks.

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
