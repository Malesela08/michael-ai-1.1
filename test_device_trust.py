import stat
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from cloud_command.api import auth_otp, command_center
from device_trust import (
    FootprintUnavailable,
    compute_footprint_hash,
    load_or_create_private_key,
    public_key_b64,
    signed_headers,
)

APPROVER = "owner@example.com"
FOOTPRINT = "a" * 64
OTHER_FOOTPRINT = "b" * 64


@pytest.fixture
def env(monkeypatch, tmp_path):
    values = {
        "AUTH_OTP_DB_PATH": str(tmp_path / "otp.db"),
        "AUTH_OTP_HASH_SECRET": "k" * 32,
        "DEVICE_TRUST_DB_PATH": str(tmp_path / "devices.db"),
        "DEVICE_TRUST_APPROVER_EMAILS": APPROVER,
        "SMTP_HOST": "smtp.example.com",
        "SMTP_PORT": "587",
        "SMTP_USER": "user",
        "SMTP_PASSWORD": "secret",
        "SMTP_FROM_EMAIL": "no-reply@example.com",
    }
    for name, value in values.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(auth_otp.secrets, "randbelow", lambda limit: 42)
    smtp = Mock()
    smtp.__enter__ = Mock(return_value=smtp)
    smtp.__exit__ = Mock(return_value=None)
    monkeypatch.setattr(auth_otp.smtplib, "SMTP", Mock(return_value=smtp))
    clock = SimpleNamespace(now=time.time())
    monkeypatch.setattr(auth_otp, "time", SimpleNamespace(time=lambda: clock.now))
    client = TestClient(command_center.app)
    client.clock = clock
    return client, tmp_path


def key_for(tmp_path, name="device"):
    return load_or_create_private_key(tmp_path / f"{name}.pem")


def enroll(client, key, device_id="car-001", footprint=FOOTPRINT):
    return client.post(
        "/auth/device/enroll",
        json={
            "device_id": device_id,
            "footprint_hash": footprint,
            "public_key": public_key_b64(key),
        },
    )


def issue_otp(client):
    assert client.post("/auth/otp/request", json={"email": APPROVER}).status_code == 200
    return "000042"


def decide(client, action, device_id="car-001", otp=None, email=APPROVER):
    return client.post(
        f"/auth/device/{action}",
        json={"device_id": device_id, "email": email, "otp": otp or issue_otp(client)},
    )


def trusted(client, tmp_path, device_id="car-001"):
    key = key_for(tmp_path)
    assert enroll(client, key, device_id).status_code == 202
    assert decide(client, "approve", device_id).status_code == 200
    return key


def call(client, key, device_id="car-001", footprint=FOOTPRINT, **kwargs):
    headers = signed_headers(
        key,
        device_id=device_id,
        footprint_hash=footprint,
        method="GET",
        path="/auth/device/whoami",
        **kwargs,
    )
    return client.get("/auth/device/whoami", headers=headers), headers


def test_approved_device_with_valid_footprint_and_signature_succeeds(env):
    client, tmp_path = env
    key = trusted(client, tmp_path)
    response, _ = call(client, key)
    assert response.status_code == 200
    assert response.json() == {"device_id": "car-001", "status": "approved"}


def test_altered_footprint_with_cloned_key_is_rejected(env):
    client, tmp_path = env
    key = trusted(client, tmp_path)
    response, _ = call(client, key, footprint=OTHER_FOOTPRINT)
    assert response.status_code == 403
    assert response.json()["detail"]["error_code"] == "DEVICE_NOT_TRUSTED"


def test_unknown_and_unapproved_devices_are_rejected(env):
    client, tmp_path = env
    key = key_for(tmp_path)
    assert call(client, key, device_id="ghost-1")[0].status_code == 403
    assert enroll(client, key).status_code == 202
    assert call(client, key)[0].status_code == 403
    assert client.get("/auth/device/whoami").status_code == 403


def test_enrollment_is_pending_and_cannot_overwrite_a_device(env):
    client, tmp_path = env
    key = trusted(client, tmp_path)
    attacker = key_for(tmp_path, "attacker")
    assert enroll(client, attacker, footprint=OTHER_FOOTPRINT).status_code == 409
    assert call(client, key)[0].status_code == 200
    assert (
        client.post(
            "/auth/device/enroll",
            json={"device_id": "x1", "footprint_hash": "z", "public_key": "q"},
        ).status_code
        == 422
    )


def test_replayed_stale_and_tampered_requests_are_rejected(env):
    client, tmp_path = env
    key = trusted(client, tmp_path)
    response, headers = call(client, key)
    assert response.status_code == 200
    assert client.get("/auth/device/whoami", headers=headers).status_code == 403
    assert call(client, key, now=time.time() - 3600)[0].status_code == 403
    other = key_for(tmp_path, "other")
    assert call(client, other)[0].status_code == 403
    assert (
        client.get("/auth/device/whoami?x=1", headers=call_headers(key)).status_code
        == 403
    )
    assert call(client, key)[0].status_code == 200


def call_headers(key):
    return signed_headers(
        key,
        device_id="car-001",
        footprint_hash=FOOTPRINT,
        method="GET",
        path="/auth/device/whoami",
    )


def test_approval_requires_authorized_email_and_a_valid_single_use_otp(env):
    client, tmp_path = env
    key = key_for(tmp_path)
    enroll(client, key)
    stranger = decide(client, "approve", otp="000042", email="evil@example.com")
    assert stranger.status_code == 403
    issue_otp(client)
    assert decide(client, "approve", otp="999999").status_code == 400
    assert call(client, key)[0].status_code == 403
    assert decide(client, "approve", otp="000042").status_code == 200
    assert decide(client, "approve", otp="000042").status_code == 400


def test_revoke_is_immediate_and_permanent(env):
    client, tmp_path = env
    key = trusted(client, tmp_path)
    assert call(client, key)[0].status_code == 200
    client.clock.now += 120
    assert decide(client, "revoke").status_code == 200
    assert call(client, key)[0].status_code == 403
    assert enroll(client, key).status_code == 409


@pytest.mark.parametrize(
    "field", ["password", "new_password", "confirm_password", "password_hash"]
)
def test_password_fields_are_rejected_everywhere(env, field):
    client, tmp_path = env
    key = key_for(tmp_path)
    body = {
        "device_id": "car-001",
        "footprint_hash": FOOTPRINT,
        "public_key": public_key_b64(key),
        field: "hunter2",
    }
    for url in ("/auth/device/enroll", "/auth/otp/request", "/api/v1/anything"):
        response = client.post(url, json=body)
        assert response.status_code == 403
        assert response.json()["error_code"] == "PASSWORD_AUTH_DISABLED"
    nested = client.post("/auth/otp/request", json={"a": [{"B": {field.upper(): 1}}]})
    assert nested.status_code == 403
    form = client.post("/auth/otp/request", data={field: "x"})
    assert form.status_code == 403
    assert client.get(f"/auth/device/whoami?{field}=x").status_code == 403


@pytest.mark.parametrize(
    "path",
    ["/auth/password", "/auth/password/reset", "/auth/passwords", "/AUTH/Password"],
)
@pytest.mark.parametrize("method", ["get", "post", "put", "patch", "delete"])
def test_password_routes_are_rejected(env, path, method):
    client, _ = env
    response = getattr(client, method)(path)
    assert response.status_code == 403
    assert response.json()["error_code"] == "PASSWORD_AUTH_DISABLED"


def test_no_password_route_exists_and_body_is_replayed(env):
    client, _ = env
    paths = command_center.app.openapi()["paths"]
    assert "/auth/device/enroll" in paths
    assert not [path for path in paths if "pass" in path.lower()]
    # A clean body must still reach the handler after being inspected.
    assert client.post("/auth/otp/request", json={"email": APPROVER}).status_code == 200


def test_footprint_is_deterministic_and_hardware_specific(tmp_path):
    def machine(name, machine_id):
        root = tmp_path / name
        (root / "etc").mkdir(parents=True)
        (root / "etc/machine-id").write_text(machine_id)
        (root / "proc").mkdir()
        (root / "proc/cpuinfo").write_text("Hardware : BCM2711\nSerial : 10000000abc\n")
        return root

    first = compute_footprint_hash(machine("a", "id-1"), {})
    assert first == compute_footprint_hash(machine("a2", "id-1"), {})
    assert len(first) == 64
    assert first != compute_footprint_hash(machine("b", "id-2"), {})


def test_footprint_requires_a_unique_identifier(tmp_path):
    (tmp_path / "proc").mkdir()
    (tmp_path / "proc/cpuinfo").write_text("Hardware : BCM2711\n")
    with pytest.raises(FootprintUnavailable):
        compute_footprint_hash(tmp_path, {})


def test_private_key_is_created_once_with_owner_only_permissions(tmp_path):
    path = tmp_path / "keys" / "device.pem"
    key = load_or_create_private_key(path)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert public_key_b64(load_or_create_private_key(path)) == public_key_b64(key)
