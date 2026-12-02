"""Prepare incident payloads for recipients without sending them externally."""

import json
from typing import Any


RECIPIENTS = frozenset({"police", "owner", "security_company"})


class ChamberedDispatchRoom:
    """Create independent, JSON-serializable dispatch payloads."""

    def __init__(self, *, live_fire: bool = False) -> None:
        if not isinstance(live_fire, bool):
            raise TypeError("live_fire must be a boolean")
        self.live_fire = live_fire

    def chamber(
        self,
        incident: dict[str, Any],
        recipients: list[str],
        files: list[dict[str, Any]] | None = None,
    ) -> list[dict[str, Any]]:
        """Validate and snapshot incident details and file references per recipient."""
        if not isinstance(incident, dict) or not incident:
            raise ValueError("incident must be a non-empty dictionary")
        if not isinstance(recipients, list) or not recipients:
            raise ValueError("recipients must be a non-empty list")
        if any(not isinstance(recipient, str) or recipient not in RECIPIENTS for recipient in recipients):
            raise ValueError("unsupported recipient")
        if len(set(recipients)) != len(recipients):
            raise ValueError("recipients must be unique")
        if files is None:
            files = []
        if not isinstance(files, list):
            raise ValueError("files must be a list of reference dictionaries")
        for file in files:
            if not isinstance(file, dict) or not any(
                isinstance(file.get(key), str) and file[key].strip()
                for key in ("file_reference", "evidence_file")
            ):
                raise ValueError("each file must contain a non-empty file_reference or evidence_file")

        # Round-tripping both validates the snapshot and detaches it from the caller.
        snapshot = json.dumps(
            {"incident": incident, "files": files}, allow_nan=False, ensure_ascii=False
        )
        return [
            {
                "recipient": recipient,
                "status": "chambered",
                "ready_to_fire": True,
                **json.loads(snapshot),
            }
            for recipient in recipients
        ]

    def fire(self, payload: dict[str, Any]) -> dict[str, str]:
        """Report a blocked dispatch; no live connector is implemented."""
        if self.live_fire is not True:
            return {"status": "blocked", "reason": "live_fire is disabled"}
        return {"status": "blocked", "reason": "live dispatch is not implemented"}
