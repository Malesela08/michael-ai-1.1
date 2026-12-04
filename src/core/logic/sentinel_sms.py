"""SMS transports for the standalone sentinel, in fallback order."""

import logging
import os
import re
import subprocess
from urllib.parse import urlsplit

import requests

if __package__:
    from .communications import send_termux_sms, validate_phone_number
else:
    from communications import send_termux_sms, validate_phone_number


logger = logging.getLogger(__name__)
TIMEOUT = 10


def _configured(names):
    values = [os.getenv(name, "").strip() for name in names]
    if not any(values):
        return None
    if not all(values):
        raise RuntimeError(f"incomplete configuration: {', '.join(names)}")
    return values


def _post(url, **kwargs):
    try:
        response = requests.post(url, timeout=TIMEOUT, allow_redirects=False, **kwargs)
    except requests.RequestException as error:
        raise RuntimeError("request failed or timed out") from error
    if not 200 <= response.status_code < 300:
        raise RuntimeError(f"request rejected (HTTP {response.status_code})")


def _smsgate(number, message):
    credentials = _configured(("SMSGATE_USERNAME", "SMSGATE_PASSWORD"))
    if credentials is None:
        return False
    url = os.getenv("SMSGATE_URL", "https://api.sms-gate.app/3rdparty/v1/messages").strip()
    try:
        parsed = urlsplit(url)
        valid_url = parsed.scheme == "https" and parsed.hostname and not parsed.username and not parsed.password
    except ValueError:
        valid_url = False
    if not valid_url:
        raise RuntimeError("SMSGATE_URL must be an HTTPS URL without embedded credentials")
    _post(url, auth=tuple(credentials), json={"textMessage": {"text": message}, "phoneNumbers": [number]})
    return True


def _textbee(number, message):
    credentials = _configured(("TEXTBEE_API_KEY",))
    if credentials is None:
        return False
    _post(
        "https://api.textbee.dev/api/v1/gateway/send-sms",
        headers={"x-api-key": credentials[0]},
        json={"recipients": [number], "message": message},
    )
    return True


def _termux(number, message):
    send_termux_sms(number, message)
    return True


def _gammu(number, message):
    try:
        subprocess.run(
            ["gammu", "sendsms", "TEXT", number, "-unicode"],
            input=message, check=True, timeout=TIMEOUT, capture_output=True, text=True,
        )
    except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
        raise RuntimeError("command failed or timed out") from error
    return True


def _twilio(number, message):
    credentials = _configured(("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_FROM_NUMBER"))
    if credentials is None:
        return False
    sid, token, sender = credentials
    if not re.fullmatch(r"AC[0-9a-fA-F]{32}", sid):
        raise RuntimeError("invalid TWILIO_ACCOUNT_SID")
    try:
        sender = validate_phone_number(sender, name="TWILIO_FROM_NUMBER")
    except ValueError as error:
        raise RuntimeError("invalid TWILIO_FROM_NUMBER") from error
    _post(
        f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json",
        auth=(sid, token), data={"To": number, "From": sender, "Body": message},
    )
    return True


def send_sms(number, message):
    """Return the accepting provider, or raise if no provider accepts the request."""
    number = validate_phone_number(number)
    if not isinstance(message, str) or not message.strip():
        raise ValueError("SMS message must be a non-empty string.")
    failures = []
    for name, send in (
        ("SMSGate", _smsgate), ("textbee", _textbee), ("Termux", _termux),
        ("Gammu", _gammu), ("Twilio", _twilio),
    ):
        try:
            if send(number, message):
                return name
        except RuntimeError as error:
            failures.append(name)
            logger.warning("%s SMS request failed: %s", name, error)
    raise RuntimeError(
        f"SMS request failed for all available providers ({', '.join(failures)}); delivery is not confirmed."
    )
