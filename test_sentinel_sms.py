import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from src.core.logic import sentinel
from src.core.logic import communications
from src.core.logic import sentinel_sms
from src.core.logic.tasks_hub import DigitalComrade


@pytest.fixture(autouse=True)
def clear_sms_provider_configuration(monkeypatch):
    for name in (
        "SMSGATE_USERNAME", "SMSGATE_PASSWORD", "SMSGATE_URL",
        "TEXTBEE_API_KEY", "TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN",
        "TWILIO_FROM_NUMBER",
    ):
        monkeypatch.delenv(name, raising=False)


@pytest.mark.parametrize("number", [None, "", "  ", "0812345678", "+012345", "+27 123456789", "+1234567890123456", "+1;echo"])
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


def test_sms_uses_validated_number_and_checked_command(monkeypatch, capsys):
    monkeypatch.setenv("MICHAEL_SENTINEL_SMS_NUMBER", " +27123456789 ")
    run = Mock()
    monkeypatch.setattr(communications.subprocess, "run", run)
    sentinel.send_sms_alert(0.125)
    run.assert_called_once_with(
        ["termux-sms-send", "-n", "+27123456789", "ALERT: High energy signal detected (Strength: 0.1250)."],
        check=True, timeout=10, capture_output=True, text=True,
    )
    assert "delivery is not confirmed" in capsys.readouterr().out


@pytest.mark.parametrize("failure", [
    FileNotFoundError("missing"),
    subprocess.CalledProcessError(1, "termux-sms-send"),
    subprocess.TimeoutExpired("termux-sms-send", 10),
])
def test_sms_command_failures_are_reported(monkeypatch, failure, capsys):
    monkeypatch.setenv("MICHAEL_SENTINEL_SMS_NUMBER", "+27123456789")
    monkeypatch.setattr(communications.subprocess, "run", Mock(side_effect=failure))
    with pytest.raises(RuntimeError, match="delivery is not confirmed"):
        sentinel.send_sms_alert(0.1)
    assert "accepted" not in capsys.readouterr().out


def test_smsgate_success_stops_fallback(monkeypatch):
    monkeypatch.setenv("SMSGATE_USERNAME", "user")
    monkeypatch.setenv("SMSGATE_PASSWORD", "secret")
    post = Mock(return_value=SimpleNamespace(status_code=202))
    run = Mock()
    monkeypatch.setattr(sentinel_sms.requests, "post", post)
    monkeypatch.setattr(communications.subprocess, "run", run)
    assert sentinel_sms.send_sms("+27123456789", "Alert") == "SMSGate"
    post.assert_called_once_with(
        "https://api.sms-gate.app/3rdparty/v1/messages",
        auth=("user", "secret"),
        json={"textMessage": {"text": "Alert"}, "phoneNumbers": ["+27123456789"]},
        timeout=10, allow_redirects=False,
    )
    run.assert_not_called()


def test_smsgate_failure_falls_back_to_textbee(monkeypatch, caplog):
    monkeypatch.setenv("SMSGATE_USERNAME", "user")
    monkeypatch.setenv("SMSGATE_PASSWORD", "secret")
    monkeypatch.setenv("TEXTBEE_API_KEY", "key")
    post = Mock(side_effect=[SimpleNamespace(status_code=503), SimpleNamespace(status_code=201)])
    monkeypatch.setattr(sentinel_sms.requests, "post", post)
    monkeypatch.setattr(communications.subprocess, "run", Mock())
    assert sentinel_sms.send_sms("+27123456789", "Alert") == "textbee"
    assert "SMSGate SMS request failed" in caplog.text
    assert post.call_args_list[1].kwargs == {
        "headers": {"x-api-key": "key"},
        "json": {"recipients": ["+27123456789"], "message": "Alert"},
        "timeout": 10, "allow_redirects": False,
    }
    communications.subprocess.run.assert_not_called()


def test_termux_failure_falls_back_to_gammu(monkeypatch):
    run = Mock(side_effect=[FileNotFoundError(), None])
    monkeypatch.setattr(communications.subprocess, "run", run)
    assert sentinel_sms.send_sms("+27123456789", "Alert") == "Gammu"
    assert run.call_args_list[1].args[0] == ["gammu", "sendsms", "TEXT", "+27123456789", "-unicode"]
    assert run.call_args_list[1].kwargs == {
        "input": "Alert", "check": True, "timeout": 10, "capture_output": True, "text": True,
    }


def test_all_earlier_failures_fall_back_to_twilio(monkeypatch):
    monkeypatch.setenv("SMSGATE_USERNAME", "user")
    monkeypatch.setenv("SMSGATE_PASSWORD", "secret")
    monkeypatch.setenv("TEXTBEE_API_KEY", "key")
    sid = "AC" + "a" * 32
    monkeypatch.setenv("TWILIO_ACCOUNT_SID", sid)
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "token")
    monkeypatch.setenv("TWILIO_FROM_NUMBER", "+441234567890")
    post = Mock(side_effect=[
        sentinel_sms.requests.Timeout("secret"),
        SimpleNamespace(status_code=503),
        SimpleNamespace(status_code=201),
    ])
    monkeypatch.setattr(sentinel_sms.requests, "post", post)
    monkeypatch.setattr(communications.subprocess, "run", Mock(side_effect=FileNotFoundError()))
    assert sentinel_sms.send_sms("+27123456789", "Alert") == "Twilio"
    post.assert_called_with(
        f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json",
        auth=(sid, "token"),
        data={"To": "+27123456789", "From": "+441234567890", "Body": "Alert"},
        timeout=10, allow_redirects=False,
    )


def test_complete_fallback_order(monkeypatch):
    for name, value in {
        "SMSGATE_USERNAME": "user", "SMSGATE_PASSWORD": "secret",
        "TEXTBEE_API_KEY": "key", "TWILIO_ACCOUNT_SID": "AC" + "a" * 32,
        "TWILIO_AUTH_TOKEN": "token", "TWILIO_FROM_NUMBER": "+441234567890",
    }.items():
        monkeypatch.setenv(name, value)
    attempts = []

    def post(url, **kwargs):
        attempts.append(url)
        return SimpleNamespace(status_code=201 if "twilio.com" in url else 503)

    def run(command, **kwargs):
        attempts.append(command[0])
        raise FileNotFoundError()

    monkeypatch.setattr(sentinel_sms.requests, "post", post)
    monkeypatch.setattr(communications.subprocess, "run", run)
    assert sentinel_sms.send_sms("+27123456789", "Alert") == "Twilio"
    assert attempts == [
        "https://api.sms-gate.app/3rdparty/v1/messages",
        "https://api.textbee.dev/api/v1/gateway/send-sms",
        "termux-sms-send", "gammu",
        "https://api.twilio.com/2010-04-01/Accounts/" + "AC" + "a" * 32 + "/Messages.json",
    ]


def test_misconfigured_providers_fail_safely_and_report_exhaustion(monkeypatch, caplog):
    monkeypatch.setenv("SMSGATE_USERNAME", "user")
    monkeypatch.setenv("TEXTBEE_API_KEY", "secret")
    monkeypatch.setenv("TWILIO_ACCOUNT_SID", "invalid")
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "secret")
    monkeypatch.setenv("TWILIO_FROM_NUMBER", "+441234567890")
    post = Mock(return_value=SimpleNamespace(status_code=401))
    monkeypatch.setattr(sentinel_sms.requests, "post", post)
    monkeypatch.setattr(communications.subprocess, "run", Mock(side_effect=FileNotFoundError()))
    with pytest.raises(RuntimeError, match="all available providers"):
        sentinel_sms.send_sms("+27123456789", "Alert")
    assert all(name in caplog.text for name in ("SMSGate", "textbee", "Termux", "Gammu", "Twilio"))
    assert "secret" not in caplog.text
    assert post.call_count == 1


@pytest.mark.parametrize("url", ["http://localhost:8080/message", "https://[bad", "https://u:p@example.com"])
def test_invalid_smsgate_url_falls_back_without_sending_credentials(monkeypatch, url):
    monkeypatch.setenv("SMSGATE_USERNAME", "user")
    monkeypatch.setenv("SMSGATE_PASSWORD", "secret")
    monkeypatch.setenv("SMSGATE_URL", url)
    post = Mock()
    monkeypatch.setattr(sentinel_sms.requests, "post", post)
    monkeypatch.setattr(communications.subprocess, "run", Mock())
    assert sentinel_sms.send_sms("+27123456789", "Alert") == "Termux"
    post.assert_not_called()


def test_sentinel_closes_sdr_when_sms_fails(monkeypatch):
    monkeypatch.setenv("MICHAEL_SENTINEL_SMS_NUMBER", "+27123456789")
    device = Mock()
    device.read_samples.return_value = [1]
    monkeypatch.setitem(sys.modules, "rtlsdr", SimpleNamespace(RtlSdr=Mock(return_value=device)))
    monkeypatch.setitem(sys.modules, "numpy", SimpleNamespace(abs=lambda samples: samples, mean=lambda samples: 1.0))
    monkeypatch.setattr(sentinel, "send_sms_alert", Mock(side_effect=RuntimeError("failed")))
    with pytest.raises(RuntimeError, match="failed"):
        sentinel.main()
    device.close.assert_called_once()


def test_simulated_security_does_not_claim_sms_was_sent():
    assert DigitalComrade().security_tactical(0.92) == "SMS_UNAVAILABLE"
    assert DigitalComrade().security_tactical(0.1) == "SECURE"
