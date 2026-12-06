# Michael AI edge and Michael AI 1.1 cloud architecture

![Michael AI edge and Michael AI 1.1 cloud architecture](assets/michael-ai-1.1-architecture.svg)

The intended architecture separates **Michael AI (Edge)** from **Michael AI 1.1
(Cloud)**. The 95% offline / 5% online split is a design target, not a measured
availability or workload guarantee. This repository contains prototypes for
both sides; the separation is conceptual and is not a verified deployment
boundary.

## Michael AI (Edge)

Home and vehicle nodes are intended to operate locally, including on Jetson
Nano hardware, using sensors, OBD-II, and local cortex/controllers. Local
operation should not wait for cloud triage or dispatch.

The repository provides an offline-first
[`MichaelCortex`](../michael_ai/cortex.py) prototype with a bounded in-memory
timeline, local subscribers, and a caller-managed sync queue. It is not
currently wired into the main hub. Local routing, the frontal-lobe policy gate,
and handlers are assembled by [`create_hub`](../michael_ai/hub.py). Relay
actions require a trusted approval callback; without one, approval is denied.
The CAN and relay handlers are simulations, not physical OBD-II or actuator
integrations. Jetson deployment and hardware integration are not established
by this repository.

The [edge telemetry sync](../michael_ai/edge_to_cloud_sync.py) retains local
records until it receives a matching cloud receipt. Configure
`MICHAEL_CLOUD_URL` with the reachable cloud base URL and
`MICHAEL_EDGE_API_KEY` with the same bearer token configured by the cloud
service; there is no localhost or HTTP default. Telemetry sync uses HTTPS for
remote deployments and the operating system's configured network route, so the
URL can point to a cloud host over the internet or a reachable edge-local
service over Wi-Fi. HTTP is allowed only when `MICHAEL_ALLOW_INSECURE_HTTP=true`
is explicitly set for a trusted test network.

## Michael AI 1.1 (Cloud)

The cloud frontal lobe and command centre is intended to provide a global
central AI core, cross-estate intelligence hub, and smart-city / municipal link.
The cloud suite's intended scope includes:

- A multi-estate central AI core that aggregates telemetry from local servers.
- The [investigation room](../michael_ai/investigation_room), including
  multi-agent case analysis, blackbox telemetry collation, evidence archival
  and cross-referencing, incident reconstruction, and security report drafting.
- Cross-estate resident and vehicle intelligence, including a unified registry
  and visitor-tracking permissions.
- Cross-site behavior and pattern analysis for anomaly detection and predictive
  trends.
- AI drone fleet management and a smart-city gateway.
- A website client concierge, remote dispatch, and automatic deletion of chat
  data after seven days as a POPIA-related privacy requirement.

These are architectural goals, not a statement that all capabilities are
implemented or operational. In particular, the website concierge, external
remote dispatch, and seven-day chat deletion are not implemented here. Evidence
archival and cross-referencing should not be assumed POPIA-compliant; legal
and technical compliance requires a separate assessment.

The existing [cloud API](../cloud_command/api/command_center.py) accepts
telemetry and arrival messages, stores them in SQLite, and returns receipts.
The [arrival queue](../cloud_command/api/arrival.py) records urgent immediate
messages in a fast lane, while the separately run
[triage worker](../cloud_command/api/triage_worker.py) performs advisory review.
Queueing does not itself deliver messages or dispatch emergency services.
Both `/api/v1/telemetry/ingest` and `/api/v1/arrival/messages` require the
`Authorization: Bearer <MICHAEL_EDGE_API_KEY>` header. Edge sync and handshake
clients must configure `MICHAEL_CLOUD_URL` and `MICHAEL_EDGE_API_KEY`; missing
or invalid credentials do not authenticate a request.
The triangle bridge sends a 10-byte whisper pulse to the arrival endpoint and
reports a cloud handshake only after receiving a matching message ID and room
receipt. A configured Wi-Fi or internet route uses the URL's normal HTTPS
network path; without a reachable endpoint and valid receipt, the pulse remains
recorded locally and the result is queued.
See the [README](../README.md#arrival-room-and-crewai-review) for details.

Use HTTPS when exposing the API beyond a trusted test network and protect the
bearer token as a secret. The API is not an emergency-response, access-control,
or autonomous enforcement system.
