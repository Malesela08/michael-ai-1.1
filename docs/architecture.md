# Michael AI 1.1 architecture

![Michael AI 1.1 request-routing architecture](assets/michael-ai-1.1-architecture.svg)

Requests enter through the CLI or API and pass through the CorpusCallosum intent
router and frontal-lobe policy gate before reaching a registered domain handler.
The handlers cover water-meter providers, local camera/video, CAN ECU
interception, relay control, the forensic vault, and an optional local
text-generation client.

Relay actions require approval from a trusted callback before a handler is
called. The callback must independently obtain human approval; if it is not
configured, relay approval is denied. See the policy implementation in
[`michael_ai/investigation_room/frontal_lobe.py`](../michael_ai/investigation_room/frontal_lobe.py).
