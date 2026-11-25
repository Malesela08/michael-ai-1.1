# Michael AI 1.1 - Threat Bulletin Parser System

## Overview

A complete threat intelligence processing pipeline for Michael AI 1.1 that transforms unstructured threat bulletins into FrontalLobe-validated briefings.

**Architecture:**
- **Layer 1**: Deterministic rules-only parser (zero external dependencies)
- **Layer 2**: Pluggable LLM adapter framework (Qwen 1 / Queen 1 / DeepSeek)
- **Layer 3**: FrontalLobe validation and briefing generation

## Key Features

✅ **Fully Deterministic Parser**
- Regex-based extraction of threat data
- Zero external model dependency
- Fast, offline-safe, fully testable
- Pre-compiled patterns for performance

✅ **Pluggable LLM Integration**
- Optional enrichment via LLM adapters
- Support for Qwen 1, Queen 1 LLM, DeepSeek
- Graceful fallback if LLM unavailable
- Configurable per-request

✅ **FrontalLobe Integration**
- Policy-based decision making
- Human-in-the-loop for critical threats
- Risk assessment and routing
- Comprehensive telemetry logging

✅ **Production-Ready**
- Schema validation and error handling
- Comprehensive test coverage
- Serialization to JSON
- Audit trail and telemetry

## Quick Start

### Installation

```python
# No additional dependencies required for core parser!
# Optional: Install LLM adapters
# pip install openai dashscope requests
```

### Basic Usage

```python
from michael_ai import parse_and_brief, SourceType

# Parse and generate briefing (end-to-end)
briefing = parse_and_brief(
    text="CRITICAL ALERT: Vehicle hijacking in Johannesburg morning rush.",
    province="Gauteng",
    source_type=SourceType.SAPS_ALERT,
    enable_llm=False  # Rules-only by default
)

# Access briefing data
print(f"Action: {briefing.action}")
print(f"Risk Level: {briefing.risk_level}")
print(f"Requires HITL: {briefing.requires_hitl}")
print(f"Routes: {briefing.dispatch_routes}")
print(f"Alert: {briefing.alert_message}")
```

### Step-by-Step Workflow

```python
from michael_ai import (
    ThreatBulletinParser,
    BriefingValidator,
    BriefingGenerator,
    SourceType,
)

# Step 1: Parse
parser = ThreatBulletinParser()
bulletin = parser.parse(
    text="Vehicle hijacking in Johannesburg",
    province="Gauteng",
    source_type=SourceType.SAPS_ALERT,
)

# Step 2: Validate
validator = BriefingValidator()
is_valid, errors = validator.validate(bulletin)
if not is_valid:
    print(f"Validation errors: {errors}")

# Step 3: Generate Briefing
generator = BriefingGenerator()
briefing = generator.generate(bulletin)

# Step 4: Access outputs
print(briefing.summary)
print(briefing.recommended_response)
print(briefing.dispatch_routes)
```

## Parsing

### ThreatBulletinParser

Deterministic parser for unstructured threat text.

**Input:** Raw threat bulletin text
**Output:** Structured `ThreatBulletin` object

#### Supported Threat Types

```python
ThreatType.VEHICLE_HIJACKING
ThreatType.ARMED_ROBBERY
ThreatType.HOME_INVASION
ThreatType.CABLE_THEFT
ThreatType.INFRASTRUCTURE_SABOTAGE
ThreatType.PERIMETER_BREACH
ThreatType.ARMED_ASSAULT
ThreatType.PROPERTY_THEFT
ThreatType.VEHICLE_THEFT
ThreatType.FORCED_ENTRY
ThreatType.TRESPASSING
ThreatType.STOLEN_CARS
ThreatType.GENERAL_INTRUSION
```

#### Supported Provinces

- Gauteng, Western Cape, KwaZulu-Natal, Eastern Cape
- Free State, Mpumalanga, Limpopo, North West, Northern Cape

#### Extracted Information

```python
bulletin = parser.parse(text, province="Gauteng")

# Core threat data
bulletin.threat_type        # ThreatType enum
bulletin.severity           # ThreatSeverity (CRITICAL/HIGH/MEDIUM/LOW/INFO)
bulletin.location           # ThreatLocation (province, city, hotspot)
bulletin.incident_count     # Number of incidents
bulletin.confidence_score   # 0.0 to 1.0

# Timing
bulletin.time_window        # TimeWindow (morning rush, evening, etc.)
bulletin.reported_at        # Datetime

# Tactics
bulletin.tactical_vectors   # List of TacticalVector (methods, tools)

# Metadata
bulletin.raw_text           # Original text
bulletin.source_url         # Optional URL
bulletin.source_type        # SourceType enum
```

### Example Parsing

```python
parser = ThreatBulletinParser()

# Example 1: Vehicle hijacking
text1 = """
CRITICAL ALERT: Vehicle hijacking in Johannesburg.
Morning rush attacks during 6-9am driveway ambushes.
5 incidents reported. Signal jamming detected.
"""
bulletin1 = parser.parse(text1, province="Gauteng")
# Result: threat_type=VEHICLE_HIJACKING, severity=CRITICAL, 
#         incident_count=5, time_window=Morning Rush

# Example 2: Cable theft
text2 = "Infrastructure sabotage: Cable theft in Western Cape. Power outage."
bulletin2 = parser.parse(text2)
# Result: threat_type=CABLE_THEFT, province=Western Cape

# Example 3: Auto-province detection
text3 = "Home invasion alert in Durban Rising Hill area"
bulletin3 = parser.parse(text3)
# Result: province=KwaZulu-Natal, hotspot=Durban
```

## LLM Enrichment (Optional)

### Available Adapters

#### Qwen 1 LLM
```python
from michael_ai import QwenLLMAdapter

adapter = QwenLLMAdapter(api_key="your-qwen-key")
if adapter.is_available():
    summary = adapter.summarize(bulletin)
```

#### DeepSeek
```python
from michael_ai import DeepSeekLLMAdapter

adapter = DeepSeekLLMAdapter(api_key="your-deepseek-key")
summary = adapter.summarize(bulletin)
```

#### Queen 1 LLM
```python
from michael_ai import QueenLLMAdapter

adapter = QueenLLMAdapter(endpoint="http://localhost:8000")
summary = adapter.summarize(bulletin)
```

### Using LLM Enrichment

```python
# Method 1: Use parse_and_brief with LLM
briefing = parse_and_brief(
    text="Raw threat bulletin...",
    enable_llm=True,
    llm_adapter="qwen"  # or "deepseek", "queen"
)

# Method 2: Manual enrichment
generator = BriefingGenerator()
briefing = generator.generate(
    bulletin,
    enable_llm_enrichment=True,
    llm_adapter="qwen"
)

# Access LLM enrichment
print(bulletin.llm_enhanced)
print(bulletin.llm_summary)
```

## Briefing Generation

### BriefingValidator

Validates threat bulletins against schema and business rules.

```python
from michael_ai import BriefingValidator

validator = BriefingValidator()
is_valid, errors = validator.validate(bulletin)

# Checks:
# - Required fields (bulletin_id, threat_type, province, severity)
# - Valid province name
# - Confidence score in range [0.0, 1.0]
# - Severity/confidence consistency
```

### BriefingGenerator

Generates FrontalLobe-validated briefings.

```python
from michael_ai import BriefingGenerator

generator = BriefingGenerator()
briefing = generator.generate(
    bulletin,
    enable_llm_enrichment=False,
    llm_adapter=None,
    trace_id=None  # auto-generated if None
)
```

**Output: FrontalLobeBriefing**

```python
briefing.bulletin_id              # Reference to source
briefing.action                   # "allow", "require_hitl", "deny"
briefing.risk_level               # "critical", "high", "medium", "low", "info"
briefing.requires_hitl            # Boolean
briefing.hitl_prompt              # Prompt for human approval

# Content
briefing.summary                  # Executive summary
briefing.tactical_assessment      # Tactical analysis
briefing.recommended_response     # Actionable response
briefing.alert_message            # Dispatch message

# Routing
briefing.dispatch_routes          # List of handler routes
# Possible routes:
#   - police_emergency
#   - incident_command
#   - executive
#   - field_teams
#   - tactical_response
#   - security_operations
#   - vehicle_security
#   - infrastructure_protection
#   - perimeter_defense

# Validation
briefing.validated                # Boolean
briefing.validation_errors        # List of error strings

# Telemetry
briefing.trace_id                 # Unique trace ID
briefing.created_at               # Timestamp
briefing.metadata                 # Dict with confidence, llm_enhanced, etc.
```

### Routing Logic

Dispatch routes are determined by:

**By Severity:**
- CRITICAL → police_emergency, incident_command, executive
- HIGH → field_teams, tactical_response
- MEDIUM/LOW → security_operations

**By Threat Type:**
- Vehicle-related → vehicle_security
- Infrastructure → infrastructure_protection
- Perimeter → perimeter_defense

## Telemetry

### Logging

```python
generator = BriefingGenerator()
briefing = generator.generate(bulletin)

# Access telemetry
telemetry = generator.get_telemetry()

# Each event contains:
# {
#   "timestamp": "2026-11-25T...",
#   "trace_id": "briefing-...",
#   "bulletin_id": "tb-...",
#   "threat_type": "vehicle_hijacking",
#   "severity": "critical",
#   "province": "Gauteng",
#   "action": "allow",
#   "requires_hitl": true,
#   "llm_adapter_used": "none",
#   "llm_enhanced": false,
#   "confidence_score": 0.85,
#   "validation_errors": 0
# }
```

## JSON Serialization

### Bulletin to JSON

```python
bulletin = parser.parse(text, province="Gauteng")
bulletin_dict = bulletin.to_dict()

import json
json_str = json.dumps(bulletin_dict)
```

### Briefing to JSON

```python
briefing_dict = briefing.to_dict()
json_str = json.dumps(briefing_dict)
```

## FrontalLobe Integration

The briefing generator integrates with the existing FrontalLobe policy engine:

```python
from michael_ai.investigation_room.frontal_lobe import FrontalLobe

generator = BriefingGenerator(frontal_lobe=FrontalLobe())
```

Policy decisions influence:
- `briefing.action` (ALLOW/REQUIRE_HITL/DENY)
- `briefing.requires_hitl` (whether human approval is needed)
- `briefing.hitl_prompt` (what to ask the human)

## Architecture Files

```
michael_ai/
├── __init__.py                              (Public API)
└── investigation_room/
    ├── threat_schemas.py                    (Data structures)
    ├── threat_parser.py                     (Rules-only parser)
    ├── llm_adapters.py                      (LLM integrations)
    ├── briefing_generator.py                (Validation & generation)
    └── frontal_lobe.py                      (Existing policy engine)

tests/
└── test_threat_bulletin_system.py           (Comprehensive tests)
```

## Performance

**Parser Performance:**
- Pre-compiled regex patterns for O(1) pattern matching
- Offline, no network calls
- ~10ms per bulletin on modern hardware

**LLM Enrichment (Optional):**
- Lazy-loaded adapters
- Fallback if LLM unavailable
- Configurable per request

**Telemetry:**
- In-memory logging, no database I/O
- Serializable to JSON for export

## Testing

Manual test suite (no pytest required):

```bash
python3 manual_test_threat_system.py
```

Expected output:
```
======================================================================
✅ ALL TESTS PASSED - System is fully functional!
======================================================================
```

## Error Handling

```python
try:
    bulletin = parser.parse(text)
except ValueError as e:
    print(f"Parse error: {e}")

validator = BriefingValidator()
is_valid, errors = validator.validate(bulletin)
if not is_valid:
    print(f"Validation failed: {errors}")

briefing = generator.generate(bulletin)
if not briefing.validated:
    print(f"Briefing validation errors: {briefing.validation_errors}")
```

## Zero External Dependencies (Core Parser)

The threat bulletin parser requires **zero external dependencies** for fast, offline testing:

- **Built-in modules only:** `re`, `uuid`, `datetime`, `enum`, `dataclasses`
- **LLM adapters optional:** Only imported when explicitly enabled

This ensures:
- ✅ Fully deterministic behavior
- ✅ Fast execution (no network calls)
- ✅ Offline testing capability
- ✅ No model dependency or variability

## Examples

See [examples/](examples/) directory for complete examples:
- Basic parsing
- LLM enrichment
- Batch processing
- Telemetry export
- Integration with existing systems

## License

Part of Michael AI 1.1 project.
