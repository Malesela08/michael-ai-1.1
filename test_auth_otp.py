import hashlib
import hmac
import smtplib
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from cloud_command.api import auth_otp, command_center


@pytest.fixture
def otp_env(monkeypatch, tmp_path):
    database = tmp_path / "auth.db"
    values = {
        "AUTH_OTP_DB_PATH": str(database),
        "AUTH_OTP_HASH_SECRET": "k" * 32,
        "SMTP_HOST": "smtp.example.com",
        "SMTP_PORT": "587",
        "SMTP_USER": "user",
        "SMTP_PASSWORD": "password",
        "SMTP_FROM_EMAIL": "no-reply@example.com",
    }
    for name, value in values.items():
        monkeypatch.setenv(name, value)
    clock = SimpleNamespace(now=1_000_000.0)
    monkeypatch.setattr(auth_otp, "time", SimpleNamespace(time=lambda: clock.now))
    monkeypatch.setattr(auth_otp.secrets, "randbelow", lambda limit: 42)
    smtp = Mock()
    smtp.__enter__ = Mock(return_value=smtp)
    smtp.__exit__ = Mock(return_value=None)
    factory = Mock(return_value=smtp)
    monkeypatch.setattr(auth_otp.smtplib, "SMTP", factory)
    return SimpleNamespace(
        client=TestClient(command_center.app),
        db=database,
        clock=clock,
        smtp=smtp,
        factory=factory,
    )


def request(client, email="user@example.com"):
    return client.post("/auth/otp/request", json={"email": email})


def verify(client, otp, email="user@example.com"):
    return client.post("/auth/otp/verify", json={"email": email, "otp": otp})


def test_request_sends_and_verifies_six_digit_code_once(otp_env):
    env = otp_env
    response = request(env.client, "User@example.com")
    assert response.status_code == 200
    assert response.json() == {"status": "sent", "expires_in": 600}
    assert env.db.stat().st_mode & 0o077 == 0
    env.factory.assert_called_once_with("smtp.example.com", 587, timeout=10)
    env.smtp.starttls.assert_called_once()
    env.smtp.login.assert_called_once_with("user", "password")
    message = env.smtp.send_message.call_args.args[0]
    assert message["To"] == "user@example.com"
    assert "000042" in message.get_content()
    with sqlite3.connect(env.db) as connection:
        row = connection.execute(
            "SELECT otp_hash, expires_at, attempt_count, is_verified FROM auth_otp"
        ).fetchone()
    expected_hash = hmac.new(
        b"k" * 32, b"user@example.com:000042", hashlib.sha256
    ).hexdigest()
    assert row == (expected_hash, env.clock.now + 600, 0, 0)
    assert verify(env.client, "000042").json() == {"status": "verified"}
    assert verify(env.client, "000042").status_code == 400
    with sqlite3.connect(env.db) as connection:
        assert connection.execute("SELECT is_verified FROM auth_otp").fetchone() == (1,)


def test_expiry_boundary_rejects_correct_code(otp_env):
    assert request(otp_env.client).status_code == 200
    otp_env.clock.now += 600
    response = verify(otp_env.client, "000042")
    assert response.status_code == 410
    assert response.json()["detail"] == "OTP expired"


def test_five_failures_lock_even_correct_code_and_resend(otp_env):
    assert request(otp_env.client).status_code == 200
    for _ in range(4):
        assert verify(otp_env.client, "000000").status_code == 400
    assert verify(otp_env.client, "000000").status_code == 429
    assert verify(otp_env.client, "000042").status_code == 429
    otp_env.clock.now += 60
    assert request(otp_env.client).status_code == 429
    otp_env.clock.now += 540
    assert request(otp_env.client).status_code == 200
    assert verify(otp_env.client, "000042").status_code == 200


def test_resend_cooldown_and_attempts_cannot_be_reset_early(otp_env, monkeypatch):
    assert request(otp_env.client).status_code == 200
    assert verify(otp_env.client, "000000").status_code == 400
    otp_env.clock.now += 59
    blocked = request(otp_env.client)
    assert blocked.status_code == 429
    assert blocked.headers["retry-after"] == "1"
    otp_env.clock.now += 1
    monkeypatch.setattr(auth_otp.secrets, "randbelow", lambda limit: 123456)
    assert request(otp_env.client).status_code == 200
    assert verify(otp_env.client, "000042").status_code == 400
    with sqlite3.connect(otp_env.db) as connection:
        assert connection.execute("SELECT attempt_count FROM auth_otp").fetchone() == (
            2,
        )
    assert verify(otp_env.client, "123456").status_code == 200


def test_smtp_failure_rolls_back_replacement(otp_env, monkeypatch, caplog):
    assert request(otp_env.client).status_code == 200
    otp_env.clock.now += 60
    monkeypatch.setattr(auth_otp.secrets, "randbelow", lambda limit: 123456)
    otp_env.smtp.send_message.side_effect = smtplib.SMTPException("sensitive detail")
    response = request(otp_env.client)
    assert response.status_code == 503
    assert "sensitive detail" not in response.text + caplog.text
    assert verify(otp_env.client, "000042").status_code == 200


def test_smtp_failure_does_not_store_or_accept_new_code(otp_env):
    otp_env.smtp.starttls.side_effect = smtplib.SMTPException("TLS failed")
    assert request(otp_env.client).status_code == 503
    assert verify(otp_env.client, "000042").status_code == 400
    with sqlite3.connect(otp_env.db) as connection:
        assert connection.execute("SELECT COUNT(*) FROM auth_otp").fetchone() == (0,)


@pytest.mark.parametrize("otp", ["42", "１２３４５６", "1234567", 123456, "abc123"])
def test_invalid_otp_format_is_rejected(otp_env, otp):
    assert request(otp_env.client).status_code == 200
    assert verify(otp_env.client, otp).status_code == 422
    with sqlite3.connect(otp_env.db) as connection:
        assert connection.execute("SELECT attempt_count FROM auth_otp").fetchone() == (
            0,
        )


def test_missing_secret_fails_closed_without_sending_or_creating_database(
    otp_env, monkeypatch
):
    monkeypatch.delenv("AUTH_OTP_HASH_SECRET")
    assert request(otp_env.client).status_code == 503
    assert verify(otp_env.client, "000042").status_code == 503
    assert not otp_env.db.exists()
    otp_env.factory.assert_not_called()


def test_missing_smtp_configuration_fails_closed(otp_env, monkeypatch):
    monkeypatch.delenv("SMTP_PASSWORD")
    assert request(otp_env.client).status_code == 503
    assert not otp_env.db.exists()
    otp_env.factory.assert_not_called()


def test_email_must_be_valid_and_cannot_inject_headers(otp_env):
    response = request(otp_env.client, "user@example.com\nBcc: other@example.com")
    assert response.status_code == 422
    otp_env.factory.assert_not_called()


def test_concurrent_requests_only_send_one_email(otp_env):
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: request(otp_env.client), range(2)))
    assert sorted(response.status_code for response in responses) == [200, 429]
    assert otp_env.smtp.send_message.call_count == 1


def test_concurrent_correct_verifications_are_one_time(otp_env):
    assert request(otp_env.client).status_code == 200
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: verify(otp_env.client, "000042"), range(2)))
    assert sorted(response.status_code for response in responses) == [200, 400]


def test_concurrent_wrong_verifications_are_counted_atomically(otp_env):
    assert request(otp_env.client).status_code == 200
    with ThreadPoolExecutor(max_workers=5) as pool:
        responses = list(pool.map(lambda _: verify(otp_env.client, "000000"), range(5)))
    assert sorted(response.status_code for response in responses) == [400] * 4 + [429]
    with sqlite3.connect(otp_env.db) as connection:
        assert connection.execute("SELECT attempt_count FROM auth_otp").fetchone() == (
            5,
        )
