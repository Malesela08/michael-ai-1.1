import pytest

from cloud_command.api.command_center import ArrivalPayload
from forensic_vault import ForensicVaultHandler
from michael_ai.parietal_lobe import ParietalLobeSpatialRoom


def test_spatial_positions_and_situational_context_are_snapshots():
    room = ParietalLobeSpatialRoom()
    details = {"status": "observed", "sensors": ["camera"]}
    zone = room.update_position("zone", "north", -25.7, 28.3, context=details)
    room.update_position("property", "home-1", -25.71, 28.31, zone="north")
    room.update_position(
        "vehicle", "car-1", -25.72, 28.32,
        zone="north", property_id="home-1", context={"event": "moving"},
    )
    details["sensors"].append("changed")
    zone["context"]["status"] = "changed"
    snapshot = room.situational_context()
    assert snapshot["zone"][0]["context"] == {"status": "observed", "sensors": ["camera"]}
    assert snapshot["property"][0]["zone"] == "north"
    assert snapshot["vehicle"][0]["property_id"] == "home-1"
    assert snapshot["vehicle"][0]["latitude"] == -25.72
    assert snapshot["vehicle"][0]["updated_at"].endswith("+00:00")

    room.update_position("vehicle", "car-1", -25.73, 28.33, zone="south")
    current = room.situational_context()
    assert len(current["vehicle"]) == 1
    assert current["vehicle"][0]["longitude"] == 28.33
    assert current["vehicle"][0]["zone"] == "south"
    assert snapshot["vehicle"][0]["zone"] == "north"
    snapshot["property"].clear()
    assert len(room.situational_context()["property"]) == 1


@pytest.mark.parametrize(
    ("kind", "entity_id", "latitude", "longitude", "kwargs"),
    [
        ("other", "x", 0, 0, {}),
        ("zone", " ", 0, 0, {}),
        ("zone", "x", 91, 0, {}),
        ("vehicle", "x", 0, -181, {}),
        ("property", "x", float("nan"), 0, {}),
        ("vehicle", "x", True, 0, {}),
        ("vehicle", "x", 0, 0, {"zone": ""}),
        ("vehicle", "x", 0, 0, {"context": {"bad": float("inf")}}),
    ],
)
def test_invalid_position_does_not_change_context(kind, entity_id, latitude, longitude, kwargs):
    room = ParietalLobeSpatialRoom()
    with pytest.raises(ValueError):
        room.update_position(kind, entity_id, latitude, longitude, **kwargs)
    assert room.situational_context() == {"zone": [], "property": [], "vehicle": []}


def test_chamber_incident_and_evidence_for_all_targets(tmp_path):
    room = ParietalLobeSpatialRoom()
    room.update_position("vehicle", "car-1", -25.72, 28.32, zone="north")
    room.update_position("property", "unrelated", -26, 28)
    incident = {
        "message_id": "arrival-1",
        "type": "intrusion_detected",
        "data": {"zone": "north", "status": "ALERT"},
    }
    evidence = ForensicVaultHandler(tmp_path).handle({"event": "intrusion"})
    files = [evidence, {"file_reference": "camera/clip.mp4", "content_type": "video/mp4"}]
    payloads = room.chamber_incident(
        incident, ["police", "owner", "security_company"], files,
        spatial_entities=[("vehicle", "car-1")],
    )

    assert [payload["recipient"] for payload in payloads] == ["police", "owner", "security_company"]
    assert all(payload["status"] == "chambered" and payload["ready_to_fire"] for payload in payloads)
    assert all(payload["incident"] == incident and payload["files"] == files for payload in payloads)
    assert all(payload["spatial_context"]["property"] == [] for payload in payloads)
    room.update_position("vehicle", "car-1", 0, 0)
    payloads[0]["spatial_context"]["vehicle"][0]["zone"] = "changed"
    assert payloads[1]["spatial_context"]["vehicle"][0]["zone"] == "north"


def test_spatial_context_requires_explicit_existing_entities():
    room = ParietalLobeSpatialRoom()
    room.update_position("zone", "north", 0, 0)
    payload = room.chamber_incident({"event": "alarm"}, ["owner"])[0]
    assert payload["spatial_context"] == {"zone": [], "property": [], "vehicle": []}
    with pytest.raises(KeyError):
        room.chamber_incident({"event": "alarm"}, ["owner"], spatial_entities=[("zone", "missing")])
    with pytest.raises(ValueError):
        room.chamber_incident({"event": "alarm"}, ["owner"], spatial_entities=[("zone", "north")] * 2)


def test_arrival_message_can_be_chambered():
    message = ArrivalPayload(
        message_id="event-1",
        timestamp="2026-11-27T08:00:00Z",
        sender="edge-1",
        type="panic_trigger",
        data={"zone": "north", "file_reference": "incident.json"},
    ).model_dump(mode="json")
    payload = ParietalLobeSpatialRoom().chamber_incident(message, ["police"])[0]
    assert payload["incident"] == message


@pytest.mark.parametrize("live_fire", [False, True])
def test_external_dispatch_is_blocked(live_fire):
    room = ParietalLobeSpatialRoom(live_fire=live_fire)
    payload = room.chamber_incident({"event": "alarm"}, ["police"])[0]
    result = room.fire(payload)
    assert result == {
        "status": "blocked",
        "reason": "live dispatch is not implemented" if live_fire else "live_fire is disabled",
    }
    assert payload["status"] == "chambered"


def test_live_fire_defaults_to_disabled():
    room = ParietalLobeSpatialRoom()
    assert room.fire(room.chamber_incident({"event": "alarm"}, ["owner"])[0]) == {
        "status": "blocked", "reason": "live_fire is disabled",
    }
