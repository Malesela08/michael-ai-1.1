import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from src.core.logic import sentinel
from src.core.logic import communications
from src.core.logic.tasks_hub import DigitalComrade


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
    with pytest.raises(RuntimeError, match="delivery is not confirmed") as exc:
        sentinel.send_sms_alert(0.1)
    assert exc.value.__cause__ is failure
    assert "accepted" not in capsys.readouterr().out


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
