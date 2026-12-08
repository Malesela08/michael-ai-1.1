"""Canonical request-signing format shared by devices and the server."""

import base64
import hashlib
import secrets
import time

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

VERSION = "MICHAEL-DEVICE-TRUST-V1"
HEADER_DEVICE_ID = "X-Device-Id"
HEADER_FOOTPRINT = "X-Device-Footprint"
HEADER_TIMESTAMP = "X-Device-Timestamp"
HEADER_NONCE = "X-Device-Nonce"
HEADER_SIGNATURE = "X-Device-Signature"


def signing_message(
    *,
    method: str,
    path: str,
    query: str,
    device_id: str,
    footprint_hash: str,
    timestamp: str,
    nonce: str,
    body: bytes,
) -> bytes:
    return "\n".join(
        [
            VERSION,
            method.upper(),
            path,
            query,
            device_id,
            footprint_hash,
            timestamp,
            nonce,
            hashlib.sha256(body).hexdigest(),
        ]
    ).encode("utf-8")


def signed_headers(
    key: Ed25519PrivateKey,
    *,
    device_id: str,
    footprint_hash: str,
    method: str,
    path: str,
    query: str = "",
    body: bytes = b"",
    now: float | None = None,
    nonce: str | None = None,
) -> dict[str, str]:
    timestamp = str(int(time.time() if now is None else now))
    nonce = nonce or secrets.token_urlsafe(24)
    signature = key.sign(
        signing_message(
            method=method,
            path=path,
            query=query,
            device_id=device_id,
            footprint_hash=footprint_hash,
            timestamp=timestamp,
            nonce=nonce,
            body=body,
        )
    )
    return {
        HEADER_DEVICE_ID: device_id,
        HEADER_FOOTPRINT: footprint_hash,
        HEADER_TIMESTAMP: timestamp,
        HEADER_NONCE: nonce,
        HEADER_SIGNATURE: base64.b64encode(signature).decode("ascii"),
    }
