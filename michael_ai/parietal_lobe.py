"""Offline spatial awareness and incident preparation."""

import json
import math
from datetime import datetime, timezone
from threading import Lock
from typing import Any

from michael_ai.dispatch_room import ChamberedDispatchRoom


class ParietalLobeSpatialRoom:
    """Track caller-supplied positions and prepare dispatch snapshots."""

    def __init__(self, *, live_fire: bool = False) -> None:
        self._dispatch = ChamberedDispatchRoom(live_fire=live_fire)
        self._positions: dict[str, dict[str, dict[str, Any]]] = {
            "zone": {}, "property": {}, "vehicle": {},
        }
        self._lock = Lock()

    def update_position(
        self,
        kind: str,
        entity_id: str,
        latitude: float,
        longitude: float,
        *,
        zone: str | None = None,
        property_id: str | None = None,
        context: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Replace an entity's latest position and caller-supplied context."""
        if not isinstance(kind, str) or kind not in self._positions:
            raise ValueError("kind must be zone, property, or vehicle")
        for name, value in (("entity_id", entity_id), ("zone", zone), ("property_id", property_id)):
            if (name == "entity_id" or value is not None) and (
                not isinstance(value, str) or not value.strip()
            ):
                raise ValueError(f"{name} must be a non-empty string")
        for name, value, limit in (
            ("latitude", latitude, 90), ("longitude", longitude, 180)
        ):
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not -limit <= value <= limit
                or not math.isfinite(value)
            ):
                raise ValueError(f"{name} must be finite and between {-limit} and {limit}")
        if context is not None and not isinstance(context, dict):
            raise ValueError("context must be a dictionary")
        context_snapshot = json.loads(json.dumps(context or {}, allow_nan=False))
        record = {
            "kind": kind,
            "entity_id": entity_id,
            "latitude": latitude,
            "longitude": longitude,
            "zone": zone,
            "property_id": property_id,
            "context": context_snapshot,
        }
        with self._lock:
            record["updated_at"] = datetime.now(timezone.utc).isoformat()
            self._positions[kind][entity_id] = record
            return json.loads(json.dumps(record))

    def situational_context(self) -> dict[str, list[dict[str, Any]]]:
        """Return a detached snapshot of all latest positions."""
        with self._lock:
            return json.loads(json.dumps({
                kind: list(positions.values())
                for kind, positions in self._positions.items()
            }))

    def chamber_incident(
        self,
        incident: dict[str, Any],
        recipients: list[str],
        files: list[dict[str, Any]] | None = None,
        *,
        spatial_entities: list[tuple[str, str]] | None = None,
    ) -> list[dict[str, Any]]:
        """Chamber details with explicitly selected spatial context."""
        if spatial_entities is None:
            spatial_entities = []
        if not isinstance(spatial_entities, list):
            raise ValueError("spatial_entities must be a list of (kind, entity_id) pairs")
        selected: dict[str, list[dict[str, Any]]] = {
            "zone": [], "property": [], "vehicle": [],
        }
        seen: set[tuple[str, str]] = set()
        with self._lock:
            for entity in spatial_entities:
                if (
                    not isinstance(entity, tuple)
                    or len(entity) != 2
                    or not isinstance(entity[0], str)
                    or entity[0] not in self._positions
                    or not isinstance(entity[1], str)
                    or not entity[1].strip()
                ):
                    raise ValueError("each spatial entity must be a (kind, entity_id) pair")
                if entity in seen:
                    raise ValueError("spatial entities must be unique")
                seen.add(entity)
                kind, entity_id = entity
                if entity_id not in self._positions[kind]:
                    raise KeyError(f"unknown {kind} entity: {entity_id}")
                selected[kind].append(self._positions[kind][entity_id])
            context = json.dumps(selected, allow_nan=False)
        payloads = self._dispatch.chamber(incident, recipients, files)
        for payload in payloads:
            payload["spatial_context"] = json.loads(context)
        return payloads

    def fire(self, payload: dict[str, Any]) -> dict[str, str]:
        """Delegate to the offline-only dispatch gate."""
        return self._dispatch.fire(payload)
