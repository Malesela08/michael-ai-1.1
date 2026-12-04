import pytest
from fastapi.testclient import TestClient

from cloud_command.api.command_center import app
from src.core.logic import communications


def test_contact_page_uses_configured_number(monkeypatch):
    monkeypatch.setenv("MICHAEL_BUSINESS_PHONE_NUMBER", " +27123456789 ")
    response = TestClient(app).get("/contact")
    assert response.status_code == 200
    assert 'href="https://wa.me/27123456789"' in response.text
    assert 'href="tel:+27123456789"' in response.text
    assert 'href="sms:+27123456789"' in response.text
    assert "WhatsApp" in response.text and ">Call</a>" in response.text and ">SMS</a>" in response.text


@pytest.mark.parametrize("number", ["", "0812345678", "+27 123456789", "+1234567890123456", '+27" onclick="x'])
def test_invalid_contact_configuration_is_not_rendered(monkeypatch, number):
    monkeypatch.setenv("MICHAEL_BUSINESS_PHONE_NUMBER", number)
    response = TestClient(app).get("/contact")
    assert response.status_code == 503
    assert response.json() == {"detail": "Business contact is not configured."}


def test_missing_contact_configuration_is_not_rendered(monkeypatch):
    monkeypatch.delenv("MICHAEL_BUSINESS_PHONE_NUMBER", raising=False)
    assert TestClient(app).get("/contact").status_code == 503


@pytest.mark.parametrize(("number", "message"), [
    ("invalid", "hello"), ("+27123456789", ""), ("+27123456789", "  "),
])
def test_termux_sms_rejects_invalid_input_without_running(monkeypatch, number, message):
    calls = []
    monkeypatch.setattr(communications.subprocess, "run", lambda *args, **kwargs: calls.append(args))
    with pytest.raises(ValueError):
        communications.send_termux_sms(number, message)
    assert not calls


def test_termux_sms_uses_explicit_recipient(monkeypatch):
    calls = []
    monkeypatch.setattr(communications.subprocess, "run", lambda *args, **kwargs: calls.append((args, kwargs)))
    communications.send_termux_sms("+441234567890", "Hello")
    assert calls[0][0][0] == ["termux-sms-send", "-n", "+441234567890", "Hello"]
    assert calls[0][1]["check"] is True
    assert calls[0][1]["timeout"] == 10
