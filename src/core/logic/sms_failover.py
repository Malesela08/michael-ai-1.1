"""Prioritized SMS request dispatch; provider acceptance is not delivery."""

import ipaddress
import logging
import math
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

import requests

if __package__:
    from .communications import send_termux_sms, validate_phone_number
else:
    from communications import send_termux_sms, validate_phone_number

logger = logging.getLogger(__name__)
TIMEOUT = 10


@dataclass(frozen=True)
class FallbackError:
    provider: str
    reason: str
    latency_ms: float


@dataclass(frozen=True)
class DispatchResult:
    provider: str
    latency_ms: float
    fallback_errors: tuple[FallbackError, ...]


class SMSDispatchError(RuntimeError):
    """All eligible providers failed or were unavailable."""

    def __init__(self, failures: tuple[FallbackError, ...]):
        super().__init__(
            "SMS request failed for all available providers; delivery is not confirmed."
        )
        self.fallback_errors = failures


@dataclass(frozen=True)
class AlertMetadata:
    device_id: str | None = None
    zone_or_vehicle_id: str | None = None
    confidence_score: float | None = None

    def __post_init__(self):
        if self.confidence_score is not None and not (
            math.isfinite(self.confidence_score) and 0 <= self.confidence_score <= 1
        ):
            raise ValueError("confidence_score must be between 0 and 1.")


def _url(value: str, name: str) -> str:
    try:
        parsed = urlsplit(value)
        hostname = parsed.hostname
        valid = (
            hostname
            and parsed.username is None
            and parsed.password is None
            and not parsed.fragment
            and parsed.port != 0
        )
        if valid and parsed.scheme == "https":
            return value
        if valid and parsed.scheme == "http":
            try:
                address = ipaddress.ip_address(hostname)
            except ValueError:
                address = None
            if hostname == "localhost" or (
                address is not None
                and (address.is_private or address.is_loopback)
                and not address.is_unspecified
            ):
                return value
    except ValueError:
        pass
    raise RuntimeError(
        f"{name} must be HTTPS or an HTTP local IP/localhost URL without credentials"
    )


def _post(url: str, **kwargs) -> None:
    try:
        response = requests.post(url, timeout=TIMEOUT, allow_redirects=False, **kwargs)
    except requests.RequestException as error:
        raise RuntimeError("request failed or timed out") from error
    if not 200 <= response.status_code < 300:
        raise RuntimeError(f"request rejected (HTTP {response.status_code})")


def _gammu(number: str, message: str) -> None:
    command = ["gammu"]
    config = os.getenv("GAMMU_CONFIG_PATH", "").strip()
    if config:
        command.extend(["-c", config])
    command.extend(["sendsms", "TEXT", number, "-unicode"])
    try:
        subprocess.run(
            command,
            input=message,
            check=True,
            timeout=TIMEOUT,
            capture_output=True,
            text=True,
        )
    except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
        raise RuntimeError("command failed or timed out") from error


def _smsgate(number: str, message: str, *, location: str = "local") -> None:
    url = os.getenv(f"SMSGATE_{location.upper()}_URL", "").strip()
    if not url:
        url = os.getenv("SMSGATE_URL", "").strip()
    token = os.getenv("SMSGATE_TOKEN", "").strip()
    username = os.getenv("SMSGATE_USERNAME", "").strip()
    password = os.getenv("SMSGATE_PASSWORD", "").strip()
    if not url and username and password and location == "cloud":
        url = "https://api.sms-gate.app/3rdparty/v1/messages"
    if not url or not (token or (username and password)):
        raise RuntimeError("not configured")
    auth = (
        {"headers": {"Authorization": f"Bearer {token}"}}
        if token
        else {"auth": (username, password)}
    )
    _post(
        _url(url, "SMSGATE_URL"),
        json={"textMessage": {"text": message}, "phoneNumbers": [number]},
        **auth,
    )


def _smsgate_local(number: str, message: str) -> None:
    _smsgate(number, message, location="local")


def _smsgate_cloud(number: str, message: str) -> None:
    _smsgate(number, message, location="cloud")


def _termux(number: str, message: str) -> None:
    if not (hasattr(sys, "getandroidapilevel") or os.getenv("ANDROID_ROOT")):
        raise RuntimeError("not running on Android")
    try:
        send_termux_sms(number, message)
    except RuntimeError as error:
        raise RuntimeError("command failed or timed out") from error


def _textbee(number: str, message: str) -> None:
    key = os.getenv("TEXTBEE_API_KEY", "").strip()
    if not key:
        raise RuntimeError("not configured")
    url = os.getenv(
        "TEXTBEE_URL", "https://api.textbee.dev/api/v1/gateway/send-sms"
    ).strip()
    payload = {"recipients": [number], "message": message}
    device_id = os.getenv("TEXTBEE_DEVICE_ID", "").strip()
    if device_id:
        payload["deviceId"] = device_id
    _post(_url(url, "TEXTBEE_URL"), headers={"x-api-key": key}, json=payload)


def _twilio(number: str, message: str) -> None:
    sid = os.getenv("TWILIO_ACCOUNT_SID", "").strip()
    token = os.getenv("TWILIO_AUTH_TOKEN", "").strip()
    sender = os.getenv("TWILIO_FROM_NUMBER", "").strip()
    if not all((sid, token, sender)):
        raise RuntimeError("not configured")
    if not re.fullmatch(r"AC[0-9a-fA-F]{32}", sid):
        raise RuntimeError("invalid TWILIO_ACCOUNT_SID")
    try:
        sender = validate_phone_number(sender, name="TWILIO_FROM_NUMBER")
    except ValueError as error:
        raise RuntimeError("invalid TWILIO_FROM_NUMBER") from error
    _post(
        f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json",
        auth=(sid, token),
        data={"To": number, "From": sender, "Body": message},
    )


def _twilio_enabled() -> bool:
    return os.getenv("TWILIO_CLIENT_FUNDED_ENABLED", "").strip().lower() == "true"


def _cloud_relay(number: str, message: str, metadata: AlertMetadata) -> DispatchResult:
    url = os.getenv("SMS_CLOUD_RELAY_URL", "").strip()
    token = os.getenv("MICHAEL_EDGE_API_KEY", "").strip()
    if not url or not token:
        raise RuntimeError("cloud relay not configured")
    if not url.startswith("https://"):
        raise RuntimeError("SMS_CLOUD_RELAY_URL must use HTTPS")
    url = _url(url, "SMS_CLOUD_RELAY_URL")
    try:
        response = requests.post(
            url,
            headers={"Authorization": f"Bearer {token}"},
            json={
                "number": number,
                "message": message,
                "device_id": metadata.device_id,
                "zone_or_vehicle_id": metadata.zone_or_vehicle_id,
                "confidence_score": metadata.confidence_score,
                "allow_paid": _twilio_enabled(),
            },
            timeout=60,
            allow_redirects=False,
        )
    except requests.RequestException as error:
        raise RuntimeError("cloud relay request failed or timed out") from error
    if not 200 <= response.status_code < 300:
        raise RuntimeError(
            f"cloud relay request rejected (HTTP {response.status_code})"
        )
    try:
        payload = response.json()
        provider = payload["provider"]
        if provider not in ("textbee", "Twilio") or (
            provider == "Twilio" and not _twilio_enabled()
        ):
            raise ValueError("invalid relay provider")
        if payload["delivery_confirmed"] is not False:
            raise ValueError("invalid delivery status")
        errors = payload["fallback_errors"]
        if not isinstance(errors, list) or len(errors) != (provider == "Twilio"):
            raise ValueError("invalid relay errors")
        relay_errors = []
        for item in errors:
            reason = item["reason"]
            latency = item["latency_ms"]
            if (
                item["provider"] != "textbee"
                or not isinstance(reason, str)
                or not re.fullmatch(
                    r"not configured|request failed or timed out|"
                    r"request rejected \(HTTP [0-9]{3}\)|"
                    r"TEXTBEE_URL must be HTTPS or an HTTP local IP/"
                    r"localhost URL without credentials",
                    reason,
                )
                or isinstance(latency, bool)
                or not isinstance(latency, (int, float))
                or not math.isfinite(latency)
                or latency < 0
            ):
                raise ValueError("invalid relay error")
            relay_errors.append(FallbackError("textbee", reason, float(latency)))
    except (ValueError, KeyError, TypeError) as error:
        raise RuntimeError("invalid cloud relay response") from error
    return DispatchResult(provider, 0.0, tuple(relay_errors))


def dispatch_relay_sms(
    number: str, message: str, metadata: AlertMetadata, *, allow_paid: bool
) -> DispatchResult:
    """Cloud relay dispatch, restricted to textbee and mutually opted-in Twilio."""
    providers = [("textbee", _textbee)]
    if allow_paid and _twilio_enabled():
        providers.append(("Twilio", _twilio))
    return _dispatch(number, message, "car", metadata, providers)


def dispatch_sms(
    number: str, message: str, *, metadata: AlertMetadata | None = None
) -> DispatchResult:
    """Send via the first accepting provider; raise SMSDispatchError on exhaustion.

    Latency is elapsed time for the complete dispatch, in milliseconds.
    A timeout is ambiguous and a subsequent attempt may send a duplicate.
    """
    number = validate_phone_number(number)
    if not isinstance(message, str) or not message.strip():
        raise ValueError("SMS message must be a non-empty string.")
    role = os.getenv("NODE_ROLE", "house").strip().lower()
    if role not in ("car", "house", "cloud"):
        raise ValueError("NODE_ROLE must be car, house, or cloud.")
    if metadata is None:
        metadata = AlertMetadata(
            device_id=os.getenv("SMS_DEVICE_ID") or None,
            zone_or_vehicle_id=os.getenv("SMS_ZONE_OR_VEHICLE_ID") or None,
        )
    if role == "car":
        providers = [
            ("Gammu", _gammu),
            ("Termux", _termux),
            ("SMSGate local", _smsgate_local),
            ("cloud_relay", lambda n, m: _cloud_relay(n, m, metadata)),
        ]
    elif role == "house":
        providers = [
            ("SMSGate local", _smsgate_local),
            ("Gammu", _gammu),
            ("Termux", _termux),
            ("textbee", _textbee),
        ]
    else:
        providers = [("textbee", _textbee), ("SMSGate cloud", _smsgate_cloud)]
    if role != "car" and _twilio_enabled():
        providers.append(("Twilio", _twilio))
    return _dispatch(number, message, role, metadata, providers)


def _dispatch(number, message, role, metadata, providers):
    number = validate_phone_number(number)
    if not isinstance(message, str) or not message.strip():
        raise ValueError("SMS message must be a non-empty string.")
    started = time.monotonic()
    failures: list[FallbackError] = []
    for name, send in providers:
        attempt = time.monotonic()
        try:
            relay_result = send(number, message)
        except RuntimeError as error:
            failure = FallbackError(
                name, str(error), (time.monotonic() - attempt) * 1000
            )
            failures.append(failure)
            logger.warning(
                "SMS provider request failed",
                extra={
                    "provider": name,
                    "node_role": role,
                    "device_id": metadata.device_id,
                    "zone_or_vehicle_id": metadata.zone_or_vehicle_id,
                    "confidence_score": metadata.confidence_score,
                    "transport_used": name,
                    "reason": failure.reason,
                    "latency_ms": failure.latency_ms,
                },
            )
            continue
        latency = (time.monotonic() - started) * 1000
        logger.info(
            "SMS provider accepted request",
            extra={
                "provider": name,
                "node_role": role,
                "device_id": metadata.device_id,
                "zone_or_vehicle_id": metadata.zone_or_vehicle_id,
                "confidence_score": metadata.confidence_score,
                "transport_used": relay_result.provider if relay_result else name,
                "latency_ms": latency,
                "fallback_count": len(failures),
            },
        )
        return DispatchResult(
            relay_result.provider if relay_result else name,
            latency,
            tuple(failures) + (relay_result.fallback_errors if relay_result else ()),
        )
    raise SMSDispatchError(tuple(failures))
