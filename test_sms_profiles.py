import logging
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from cloud_command.api import command_center
from src.core.logic import sms_failover


@pytest.fixture(autouse=True)
def clear_configuration(monkeypatch):
    for name in (
        "NODE_ROLE",
        "SMS_DEVICE_ID",
        "SMS_ZONE_OR_VEHICLE_ID",
        "SMS_CLOUD_RELAY_URL",
        "MICHAEL_EDGE_API_KEY",
        "TWILIO_CLIENT_FUNDED_ENABLED",
    ):
        monkeypatch.delenv(name, raising=False)


def test_invalid_role_fails_before_sending(monkeypatch):
    monkeypatch.setenv("NODE_ROLE", "invalid")
    send = Mock()
    monkeypatch.setattr(sms_failover, "_gammu", send)
    with pytest.raises(ValueError, match="NODE_ROLE"):
        sms_failover.dispatch_sms("+27123456789", "Alert")
    send.assert_not_called()


@pytest.mark.parametrize("role", ["car", "house", "cloud"])
def test_paid_provider_is_never_attempted_without_opt_in(monkeypatch, role):
    monkeypatch.setenv("NODE_ROLE", role)
    for name in ("_gammu", "_smsgate_local", "_termux", "_textbee", "_smsgate_cloud"):
        monkeypatch.setattr(
            sms_failover, name, Mock(side_effect=RuntimeError("failed"))
        )
    twilio = Mock()
    relay = Mock(side_effect=RuntimeError("failed"))
    monkeypatch.setattr(sms_failover, "_twilio", twilio)
    monkeypatch.setattr(sms_failover, "_cloud_relay", relay)
    with pytest.raises(sms_failover.SMSDispatchError):
        sms_failover.dispatch_sms("+27123456789", "Alert")
    twilio.assert_not_called()
    assert relay.call_count == (1 if role == "car" else 0)


def test_success_log_contains_structured_metadata(monkeypatch, caplog):
    monkeypatch.setenv("NODE_ROLE", "cloud")
    monkeypatch.setattr(sms_failover, "_textbee", Mock(return_value=None))
    caplog.set_level(logging.INFO, logger=sms_failover.__name__)
    result = sms_failover.dispatch_sms(
        "+27123456789",
        "Alert",
        metadata=sms_failover.AlertMetadata("device", "zone", 0.72),
    )
    assert result.provider == "textbee"
    record = caplog.records[-1]
    assert (
        record.node_role,
        record.device_id,
        record.zone_or_vehicle_id,
        record.confidence_score,
        record.transport_used,
    ) == ("cloud", "device", "zone", 0.72, "textbee")


@pytest.mark.parametrize("score", [-0.1, 1.1, float("nan"), float("inf")])
def test_invalid_confidence_is_rejected(score):
    with pytest.raises(ValueError, match="confidence_score"):
        sms_failover.AlertMetadata(confidence_score=score)


def test_car_calls_relay_with_auth_and_metadata(monkeypatch):
    monkeypatch.setenv("NODE_ROLE", "car")
    monkeypatch.setenv("SMS_CLOUD_RELAY_URL", "https://cloud.example/api/v1/sms/relay")
    monkeypatch.setenv("MICHAEL_EDGE_API_KEY", "shared-secret")
    monkeypatch.setenv("TWILIO_CLIENT_FUNDED_ENABLED", "true")
    for name in ("_gammu", "_termux", "_smsgate_local"):
        monkeypatch.setattr(
            sms_failover, name, Mock(side_effect=RuntimeError("failed"))
        )
    post = Mock(
        return_value=SimpleNamespace(
            status_code=200,
            json=lambda: {
                "provider": "Twilio",
                "delivery_confirmed": False,
                "fallback_errors": [
                    {
                        "provider": "textbee",
                        "reason": "request failed or timed out",
                        "latency_ms": 3.0,
                    }
                ],
            },
        )
    )
    monkeypatch.setattr(sms_failover.requests, "post", post)
    result = sms_failover.dispatch_sms(
        "+27123456789",
        "Alert",
        metadata=sms_failover.AlertMetadata("car-1", "v-1", 0.9),
    )
    assert result.provider == "Twilio"
    assert [error.provider for error in result.fallback_errors] == [
        "Gammu",
        "Termux",
        "SMSGate local",
        "textbee",
    ]
    post.assert_called_once_with(
        "https://cloud.example/api/v1/sms/relay",
        headers={"Authorization": "Bearer shared-secret"},
        json={
            "number": "+27123456789",
            "message": "Alert",
            "device_id": "car-1",
            "zone_or_vehicle_id": "v-1",
            "confidence_score": 0.9,
            "allow_paid": True,
        },
        timeout=60,
        allow_redirects=False,
    )


def test_car_rejects_insecure_relay_and_unapproved_paid_response(monkeypatch):
    monkeypatch.setenv("MICHAEL_EDGE_API_KEY", "secret")
    monkeypatch.setenv("SMS_CLOUD_RELAY_URL", "http://localhost/api/v1/sms/relay")
    post = Mock()
    monkeypatch.setattr(sms_failover.requests, "post", post)
    with pytest.raises(RuntimeError, match="HTTPS"):
        sms_failover._cloud_relay("+27123456789", "Alert", sms_failover.AlertMetadata())
    post.assert_not_called()
    monkeypatch.setenv("SMS_CLOUD_RELAY_URL", "https://cloud.example/api/v1/sms/relay")
    post.return_value = SimpleNamespace(
        status_code=200, json=lambda: {"provider": "Twilio"}
    )
    with pytest.raises(RuntimeError, match="invalid cloud relay response"):
        sms_failover._cloud_relay("+27123456789", "Alert", sms_failover.AlertMetadata())


@pytest.mark.parametrize(
    ("client_paid", "server_paid", "expected"),
    [(False, False, 503), (False, True, 503), (True, False, 503), (True, True, 200)],
)
def test_relay_requires_auth_and_both_paid_opt_ins(
    monkeypatch, client_paid, server_paid, expected
):
    monkeypatch.setenv("MICHAEL_EDGE_API_KEY", "shared")
    monkeypatch.setenv("TWILIO_CLIENT_FUNDED_ENABLED", str(server_paid))
    textbee = Mock(side_effect=RuntimeError("failed"))
    twilio = Mock(return_value=None)
    monkeypatch.setattr(sms_failover, "_textbee", textbee)
    monkeypatch.setattr(sms_failover, "_twilio", twilio)
    payload = {"number": "+27123456789", "message": "Alert", "allow_paid": client_paid}
    client = TestClient(command_center.app)
    assert client.post("/api/v1/sms/relay", json=payload).status_code == 401
    textbee.assert_not_called()
    response = client.post(
        "/api/v1/sms/relay", json=payload, headers={"Authorization": "Bearer shared"}
    )
    assert response.status_code == expected
    assert twilio.call_count == (1 if expected == 200 else 0)
    if expected == 200:
        body = response.json()
        assert body["provider"] == "Twilio"
        assert body["delivery_confirmed"] is False
        assert body["fallback_errors"][0]["provider"] == "textbee"


def test_cloud_relay_uses_textbee_before_twilio(monkeypatch):
    monkeypatch.setenv("TWILIO_CLIENT_FUNDED_ENABLED", "true")
    textbee, twilio = Mock(return_value=None), Mock(return_value=None)
    monkeypatch.setattr(sms_failover, "_textbee", textbee)
    monkeypatch.setattr(sms_failover, "_twilio", twilio)
    result = sms_failover.dispatch_relay_sms(
        "+27123456789", "Alert", sms_failover.AlertMetadata(), allow_paid=True
    )
    assert result.provider == "textbee"
    textbee.assert_called_once()
    twilio.assert_not_called()


def test_car_to_cloud_relay_round_trip(monkeypatch, caplog):
    monkeypatch.setenv("NODE_ROLE", "car")
    monkeypatch.setenv("SMS_CLOUD_RELAY_URL", "https://cloud.example/api/v1/sms/relay")
    monkeypatch.setenv("MICHAEL_EDGE_API_KEY", "shared")
    for name in ("_gammu", "_termux", "_smsgate_local"):
        monkeypatch.setattr(
            sms_failover, name, Mock(side_effect=RuntimeError("unavailable"))
        )
    textbee = Mock(return_value=None)
    monkeypatch.setattr(sms_failover, "_textbee", textbee)
    client = TestClient(command_center.app)

    def relay_post(url, *, headers, json, **kwargs):
        return client.post("/api/v1/sms/relay", headers=headers, json=json)

    monkeypatch.setattr(sms_failover.requests, "post", relay_post)
    caplog.set_level(logging.INFO, logger=sms_failover.__name__)
    result = sms_failover.dispatch_sms(
        "+27123456789",
        "Alert",
        metadata=sms_failover.AlertMetadata("car-1", "vehicle-1", 0.9),
    )
    assert result.provider == "textbee"
    textbee.assert_called_once_with("+27123456789", "Alert")
    assert [record.transport_used for record in caplog.records] == [
        "Gammu",
        "Termux",
        "SMSGate local",
        "textbee",
        "textbee",
    ]
    assert all(
        record.node_role == "car" and record.device_id == "car-1"
        for record in caplog.records
    )


def test_relay_rejects_invalid_payload_before_dispatch(monkeypatch):
    monkeypatch.setenv("MICHAEL_EDGE_API_KEY", "shared")
    textbee = Mock()
    monkeypatch.setattr(sms_failover, "_textbee", textbee)
    client = TestClient(command_center.app, headers={"Authorization": "Bearer shared"})
    for payload in (
        {"number": "not-a-number", "message": "Alert"},
        {"number": "+27123456789", "message": " "},
        {"number": "+27123456789", "message": "Alert", "confidence_score": 1.1},
        {"number": "+27123456789", "message": "Alert", "allow_paid": "true"},
    ):
        assert client.post("/api/v1/sms/relay", json=payload).status_code == 422
    textbee.assert_not_called()
