import pytest

from forensic_vault import ForensicVaultHandler
from michael_ai.dispatch_room import ChamberedDispatchRoom


def test_chamber_incident_and_vault_evidence_metadata(tmp_path):
    evidence = ForensicVaultHandler(tmp_path).handle({"event": "intrusion"})
    evidence_file = evidence["evidence_file"]
    incident = {
        "message_id": "arrival-1",
        "type": "intrusion_detected",
        "data": {"zone": "north", "status": "ALERT"},
    }
    files = [evidence, {"file_reference": "camera/clip.mp4", "content_type": "video/mp4"}]

    payloads = ChamberedDispatchRoom().chamber(incident, ["police", "owner"], files)
    assert [item["recipient"] for item in payloads] == ["police", "owner"]
    assert all(item["status"] == "chambered" and item["ready_to_fire"] is True for item in payloads)
    assert payloads[0]["incident"] == incident
    assert payloads[0]["files"] == files

    incident["data"]["zone"] = "changed"
    files[0]["evidence_file"] = "changed"
    payloads[0]["incident"]["data"]["zone"] = "different"
    assert payloads[1]["incident"]["data"]["zone"] == "north"
    assert payloads[1]["files"][0]["evidence_file"] == evidence_file


@pytest.mark.parametrize("recipient", ["police", "owner", "security_company"])
def test_chamber_targets_only_requested_recipient(recipient):
    payloads = ChamberedDispatchRoom().chamber({"event": "alarm"}, [recipient])
    assert len(payloads) == 1
    assert payloads[0]["recipient"] == recipient
    assert payloads[0]["files"] == []


@pytest.mark.parametrize(
    ("incident", "recipients", "files"),
    [
        ({}, ["police"], []),
        ({"event": "alarm"}, [], []),
        ({"event": "alarm"}, ["unknown"], []),
        ({"event": "alarm"}, ["owner", "owner"], []),
        ({"event": "alarm"}, ["owner"], [{"file_reference": " "}]),
        ({"event": "alarm"}, ["owner"], ["file.txt"]),
        ({"event": float("nan")}, ["owner"], []),
    ],
)
def test_invalid_payloads_are_not_chambered(incident, recipients, files):
    with pytest.raises(ValueError):
        ChamberedDispatchRoom().chamber(incident, recipients, files)


@pytest.mark.parametrize("live_fire", [False, True])
def test_fire_is_blocked_even_when_live_fire_requested(live_fire):
    room = ChamberedDispatchRoom(live_fire=live_fire)
    payload = room.chamber({"event": "alarm"}, ["police"])[0]
    result = room.fire(payload)
    assert result["status"] == "blocked"
    assert room.live_fire is False
    assert result["reason"] == "live_fire is disabled"
    assert payload["status"] == "chambered"


def test_live_fire_defaults_to_disabled_and_requires_boolean():
    assert ChamberedDispatchRoom().live_fire is False
    with pytest.raises(TypeError):
        ChamberedDispatchRoom(live_fire="false")
    with pytest.raises(AttributeError):
        ChamberedDispatchRoom().live_fire = True
