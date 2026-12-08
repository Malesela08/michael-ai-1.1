import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from src.core.logic import communications, sentinel, sms_failover
from src.core.logic.tasks_hub import DigitalComrade


@pytest.fixture(autouse=True)
def clear_sms_provider_configuration(monkeypatch):
    for name in (
        "SMSGATE_USERNAME",
        "SMSGATE_PASSWORD",
        "SMSGATE_URL",
        "SMSGATE_LOCAL_URL",
        "SMSGATE_CLOUD_URL",
        "SMSGATE_TOKEN",
        "TEXTBEE_API_KEY",
        "TEXTBEE_DEVICE_ID",
        "TEXTBEE_URL",
        "GAMMU_CONFIG_PATH",
        "ANDROID_ROOT",
        "TWILIO_ACCOUNT_SID",
        "TWILIO_AUTH_TOKEN",
        "TWILIO_FROM_NUMBER",
        "TWILIO_CLIENT_FUNDED_ENABLED",
        "NODE_ROLE",
        "SMS_DEVICE_ID",
        "SMS_ZONE_OR_VEHICLE_ID",
        "SMS_CLOUD_RELAY_URL",
        "MICHAEL_EDGE_API_KEY",
    ):
        monkeypatch.delenv(name, raising=False)


@pytest.mark.parametrize(
    "number",
    [
        None,
        "",
        "  ",
        "0812345678",
        "+012345",
        "+27 123456789",
        "+1234567890123456",
        "+1;echo",
    ],
)
def test_invalid_recipient_fails_before_running_command(monkeypatch, number):
    if number is None:
        monkeypatch.delenv("MICHAEL_SENTINEL_SMS_NUMBER", raising=False)
    else:
        monkeypatch.setenv("MICHAEL_SENTINEL_SMS_NUMBER", number)
    run = Mock()
    monkeypatch.setattr(communications.subprocess, "run", run)
    with pytest.raises(ValueError, match="MICHAEL_SENTINEL_SMS_NUMBER"):
        sentinel.send_sms_alert(0.1)
    run.assert_not_called()


def test_sentinel_uses_validated_number_and_reports_acceptance(monkeypatch, capsys):
    monkeypatch.setenv("MICHAEL_SENTINEL_SMS_NUMBER", " +27123456789 ")
    send = Mock(return_value="Gammu")
    monkeypatch.setattr(sentinel, "send_sms", send)
    sentinel.send_sms_alert(0.125)
    send.assert_called_once_with(
        "+27123456789", "ALERT: High energy signal detected (Strength: 0.1250)."
    )
    assert "Gammu" in capsys.readouterr().out


def test_first_success_stops_backups(monkeypatch):
    providers = [Mock(return_value=None) for _ in range(5)]
    for name, provider in zip(
        ("_gammu", "_smsgate_local", "_termux", "_textbee", "_twilio"),
        providers,
        strict=True,
    ):
        monkeypatch.setattr(sms_failover, name, provider)
    monkeypatch.setenv("TWILIO_CLIENT_FUNDED_ENABLED", "true")
    result = sms_failover.dispatch_sms("+27123456789", "Alert")
    assert result.provider == "SMSGate local"
    assert result.latency_ms >= 0
    assert result.fallback_errors == ()
    providers[1].assert_called_once_with("+27123456789", "Alert")
    for provider in providers[:1] + providers[2:]:
        provider.assert_not_called()


@pytest.mark.parametrize(
    ("role", "attributes", "names"),
    [
        (
            "house",
            ("_smsgate_local", "_gammu", "_termux", "_textbee", "_twilio"),
            ("SMSGate local", "Gammu", "Termux", "textbee", "Twilio"),
        ),
        (
            "cloud",
            ("_textbee", "_smsgate_cloud", "_twilio"),
            ("textbee", "SMSGate cloud", "Twilio"),
        ),
        (
            "car",
            ("_gammu", "_termux", "_smsgate_local", "_cloud_relay"),
            ("Gammu", "Termux", "SMSGate local", "cloud_relay"),
        ),
    ],
)
def test_fallback_order_and_metadata(monkeypatch, caplog, role, attributes, names):
    attempts = []
    for attribute, name in zip(attributes, names, strict=True):

        def send(*args, provider=name):
            attempts.append(provider)
            raise RuntimeError("request failed or timed out")

        monkeypatch.setattr(sms_failover, attribute, send)
    monkeypatch.setenv("NODE_ROLE", role)
    monkeypatch.setenv("TWILIO_CLIENT_FUNDED_ENABLED", "true")
    metadata = sms_failover.AlertMetadata("device", "zone", 0.9)
    with pytest.raises(sms_failover.SMSDispatchError) as exc:
        sms_failover.dispatch_sms("+27123456789", "Alert", metadata=metadata)
    assert attempts == list(names)
    assert [error.provider for error in exc.value.fallback_errors] == list(names)
    assert all(
        error.reason == "request failed or timed out"
        for error in exc.value.fallback_errors
    )
    assert all(error.latency_ms >= 0 for error in exc.value.fallback_errors)
    assert [record.transport_used for record in caplog.records] == list(names)
    for record in caplog.records:
        assert (
            record.node_role,
            record.device_id,
            record.zone_or_vehicle_id,
            record.confidence_score,
        ) == (role, "device", "zone", 0.9)


@pytest.mark.parametrize("enabled", ["false", "", "1", "yes"])
def test_twilio_not_attempted_without_explicit_opt_in(monkeypatch, enabled):
    for name in ("_gammu", "_smsgate_local", "_termux", "_textbee"):
        monkeypatch.setattr(
            sms_failover, name, Mock(side_effect=RuntimeError("unavailable"))
        )
    twilio = Mock()
    monkeypatch.setattr(sms_failover, "_twilio", twilio)
    monkeypatch.setenv("TWILIO_CLIENT_FUNDED_ENABLED", enabled)
    with pytest.raises(sms_failover.SMSDispatchError) as exc:
        sms_failover.dispatch_sms("+27123456789", "Alert")
    assert [error.provider for error in exc.value.fallback_errors] == [
        "SMSGate local",
        "Gammu",
        "Termux",
        "textbee",
    ]
    twilio.assert_not_called()


@pytest.mark.parametrize(
    "failure",
    [
        FileNotFoundError(),
        subprocess.CalledProcessError(1, "gammu"),
        subprocess.TimeoutExpired("gammu", 10),
    ],
)
def test_gammu_command_failures_trigger_smsgate(monkeypatch, failure):
    monkeypatch.setenv("NODE_ROLE", "car")
    monkeypatch.setenv("GAMMU_CONFIG_PATH", "/path/to/config")
    monkeypatch.setenv("SMSGATE_URL", "http://192.168.1.10:8080/3rdparty/v1/messages")
    monkeypatch.setenv("SMSGATE_TOKEN", "secret")
    run = Mock(side_effect=failure)
    post = Mock(return_value=SimpleNamespace(status_code=202))
    monkeypatch.setattr(sms_failover.subprocess, "run", run)
    monkeypatch.setattr(sms_failover.requests, "post", post)
    result = sms_failover.dispatch_sms("+27123456789", "Alert")
    assert result.provider == "SMSGate local"
    run.assert_called_once_with(
        [
            "gammu",
            "-c",
            "/path/to/config",
            "sendsms",
            "TEXT",
            "+27123456789",
            "-unicode",
        ],
        input="Alert",
        check=True,
        timeout=10,
        capture_output=True,
        text=True,
    )
    post.assert_called_once_with(
        "http://192.168.1.10:8080/3rdparty/v1/messages",
        headers={"Authorization": "Bearer secret"},
        json={"textMessage": {"text": "Alert"}, "phoneNumbers": ["+27123456789"]},
        timeout=10,
        allow_redirects=False,
    )


def test_real_transport_fallback_order_and_twilio_request(monkeypatch):
    for name, value in {
        "ANDROID_ROOT": "/system",
        "SMSGATE_URL": "https://gateway.example/3rdparty/v1/messages",
        "SMSGATE_TOKEN": "gateway-secret",
        "TEXTBEE_API_KEY": "bee-secret",
        "TEXTBEE_DEVICE_ID": "device",
        "TWILIO_ACCOUNT_SID": "AC" + "a" * 32,
        "TWILIO_AUTH_TOKEN": "twilio-secret",
        "TWILIO_FROM_NUMBER": "+441234567890",
        "TWILIO_CLIENT_FUNDED_ENABLED": "true",
    }.items():
        monkeypatch.setenv(name, value)
    calls = []

    def run(command, **kwargs):
        calls.append(command[0])
        raise FileNotFoundError()

    def post(url, **kwargs):
        if "gateway.example" in url:
            calls.append("SMSGate")
            raise sms_failover.requests.Timeout("private detail")
        if "textbee.dev" in url:
            calls.append("textbee")
            assert kwargs["json"]["deviceId"] == "device"
            return SimpleNamespace(status_code=503)
        calls.append("Twilio")
        assert kwargs["auth"] == ("AC" + "a" * 32, "twilio-secret")
        assert kwargs["data"] == {
            "To": "+27123456789",
            "From": "+441234567890",
            "Body": "Alert",
        }
        return SimpleNamespace(status_code=201)

    monkeypatch.setattr(sms_failover.subprocess, "run", run)
    monkeypatch.setattr(sms_failover.requests, "post", post)
    result = sms_failover.dispatch_sms("+27123456789", "Alert")
    assert calls == ["SMSGate", "gammu", "termux-sms-send", "textbee", "Twilio"]
    assert result.provider == "Twilio"
    assert "private detail" not in repr(result.fallback_errors)


def test_termux_is_not_invoked_outside_android(monkeypatch):
    send = Mock()
    monkeypatch.setattr(sms_failover, "send_termux_sms", send)
    with pytest.raises(RuntimeError, match="not running on Android"):
        sms_failover._termux("+27123456789", "Alert")
    send.assert_not_called()


def test_termux_acceptance_on_android(monkeypatch):
    monkeypatch.setenv("ANDROID_ROOT", "/system")
    send = Mock()
    monkeypatch.setattr(sms_failover, "send_termux_sms", send)
    sms_failover._termux("+27123456789", "Alert")
    send.assert_called_once_with("+27123456789", "Alert")


def test_textbee_default_device_and_self_hosted_endpoint(monkeypatch):
    monkeypatch.setenv("TEXTBEE_API_KEY", "secret")
    monkeypatch.setenv("TEXTBEE_URL", "http://192.168.1.20/api/v1/gateway/send-sms")
    post = Mock(return_value=SimpleNamespace(status_code=200))
    monkeypatch.setattr(sms_failover.requests, "post", post)
    sms_failover._textbee("+27123456789", "Alert")
    post.assert_called_once_with(
        "http://192.168.1.20/api/v1/gateway/send-sms",
        headers={"x-api-key": "secret"},
        json={"recipients": ["+27123456789"], "message": "Alert"},
        timeout=10,
        allow_redirects=False,
    )


@pytest.mark.parametrize(
    "url",
    [
        "http://example.com/message",
        "https://u:p@example.com",
        "https://@example.com",
        "https://[bad",
    ],
)
def test_invalid_gateway_url_never_sends_credentials(monkeypatch, url):
    monkeypatch.setenv("SMSGATE_URL", url)
    monkeypatch.setenv("SMSGATE_TOKEN", "secret")
    post = Mock()
    monkeypatch.setattr(sms_failover.requests, "post", post)
    with pytest.raises(RuntimeError, match="SMSGATE_URL"):
        sms_failover._smsgate_cloud("+27123456789", "Alert")
    post.assert_not_called()


def test_legacy_smsgate_basic_auth(monkeypatch):
    monkeypatch.setenv("SMSGATE_USERNAME", "user")
    monkeypatch.setenv("SMSGATE_PASSWORD", "secret")
    post = Mock(return_value=SimpleNamespace(status_code=202))
    monkeypatch.setattr(sms_failover.requests, "post", post)
    sms_failover._smsgate_cloud("+27123456789", "Alert")
    assert post.call_args.kwargs["auth"] == ("user", "secret")
    assert post.call_args.args[0] == "https://api.sms-gate.app/3rdparty/v1/messages"


def test_sentinel_closes_sdr_when_sms_fails(monkeypatch):
    monkeypatch.setenv("MICHAEL_SENTINEL_SMS_NUMBER", "+27123456789")
    device = Mock()
    device.read_samples.return_value = [1]
    monkeypatch.setitem(
        sys.modules, "rtlsdr", SimpleNamespace(RtlSdr=Mock(return_value=device))
    )
    monkeypatch.setitem(
        sys.modules,
        "numpy",
        SimpleNamespace(abs=lambda samples: samples, mean=lambda samples: 1.0),
    )
    monkeypatch.setattr(
        sentinel, "send_sms_alert", Mock(side_effect=RuntimeError("failed"))
    )
    with pytest.raises(RuntimeError, match="failed"):
        sentinel.main()
    device.close.assert_called_once()


def test_simulated_security_does_not_claim_sms_was_sent():
    assert DigitalComrade().security_tactical(0.92) == "SMS_UNAVAILABLE"
    assert DigitalComrade().security_tactical(0.1) == "SECURE"
