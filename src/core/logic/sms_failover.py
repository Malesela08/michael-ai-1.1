"""Prioritized SMS request dispatch; provider acceptance is not delivery."""

import ipaddress
import logging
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


def _smsgate(number: str, message: str) -> None:
    url = os.getenv("SMSGATE_URL", "").strip()
    token = os.getenv("SMSGATE_TOKEN", "").strip()
    username = os.getenv("SMSGATE_USERNAME", "").strip()
    password = os.getenv("SMSGATE_PASSWORD", "").strip()
    if not url and username and password:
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


def dispatch_sms(number: str, message: str) -> DispatchResult:
    """Send via the first accepting provider; raise SMSDispatchError on exhaustion.

    Latency is elapsed time for the complete dispatch, in milliseconds.
    A timeout is ambiguous and a subsequent attempt may send a duplicate.
    """
    number = validate_phone_number(number)
    if not isinstance(message, str) or not message.strip():
        raise ValueError("SMS message must be a non-empty string.")
    started = time.monotonic()
    failures: list[FallbackError] = []
    providers = [
        ("Gammu", _gammu),
        ("SMSGate", _smsgate),
        ("Termux", _termux),
        ("textbee", _textbee),
    ]
    if os.getenv("TWILIO_CLIENT_FUNDED_ENABLED", "").strip().lower() == "true":
        providers.append(("Twilio", _twilio))
    for name, send in providers:
        attempt = time.monotonic()
        try:
            send(number, message)
        except RuntimeError as error:
            failure = FallbackError(
                name, str(error), (time.monotonic() - attempt) * 1000
            )
            failures.append(failure)
            logger.warning(
                "SMS provider request failed",
                extra={
                    "provider": name,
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
                "latency_ms": latency,
                "fallback_count": len(failures),
            },
        )
        return DispatchResult(name, latency, tuple(failures))
    raise SMSDispatchError(tuple(failures))
