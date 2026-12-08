"""Passwordless device enrolment and hardware-footprint request authentication."""

import base64
import binascii
import hmac
import logging
import os
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import EmailStr, Field

from device_trust import protocol

from . import auth_otp
from .password_guard import PasswordFreeModel

router = APIRouter(prefix="/auth/device", tags=["device trust"])
logger = logging.getLogger(__name__)

MAX_CLOCK_SKEW = 60
NONCE_RETENTION = 2 * MAX_CLOCK_SKEW
MAX_SIGNED_BODY = 1_048_576
DEVICE_ID = r"^[A-Za-z0-9._-]{3,64}$"
FOOTPRINT = r"^[0-9a-f]{64}$"
PUBLIC_KEY = r"^[A-Za-z0-9+/]{43}=$"


class DeviceNotTrusted(Exception):
    def __init__(self, reason: str) -> None:
        self.reason = reason


def _database_path() -> Path:
    configured = os.getenv("DEVICE_TRUST_DB_PATH")
    if configured:
        return Path(configured).expanduser().resolve()
    return Path(__file__).resolve().parents[2] / "device_trust.db"


def _connection() -> sqlite3.Connection:
    path = _database_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_CREAT | os.O_WRONLY, 0o600)
    os.close(descriptor)
    connection = sqlite3.connect(path, timeout=15)
    try:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS devices (
                device_id TEXT PRIMARY KEY,
                footprint_hash TEXT NOT NULL,
                public_key TEXT NOT NULL,
                status TEXT NOT NULL
                    CHECK (status IN ('pending', 'approved', 'revoked')),
                created_at REAL NOT NULL,
                approved_at REAL,
                approved_by TEXT,
                revoked_at REAL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS device_nonces (
                device_id TEXT NOT NULL,
                nonce TEXT NOT NULL,
                expires_at REAL NOT NULL,
                PRIMARY KEY (device_id, nonce)
            )
            """
        )
    except sqlite3.Error:
        connection.close()
        raise
    return connection


def _unavailable() -> HTTPException:
    return HTTPException(status_code=503, detail="Device trust is unavailable")


def _approvers() -> set[str]:
    raw = os.getenv("DEVICE_TRUST_APPROVER_EMAILS", "")
    return {item.strip().lower() for item in raw.split(",") if item.strip()}


class EnrollRequest(PasswordFreeModel):
    device_id: str = Field(pattern=DEVICE_ID)
    footprint_hash: str = Field(pattern=FOOTPRINT)
    public_key: str = Field(pattern=PUBLIC_KEY)


class ApproverRequest(PasswordFreeModel):
    device_id: str = Field(pattern=DEVICE_ID)
    email: EmailStr
    otp: str = Field(pattern=r"^[0-9]{6}$", strict=True)


def _authorize_approver(payload: ApproverRequest) -> str:
    email = str(payload.email).lower()
    approvers = _approvers()
    if not approvers:
        raise _unavailable()
    if email not in approvers:
        raise HTTPException(status_code=403, detail="Not an authorized approver")
    auth_otp.check_otp(email, payload.otp)
    return email


@router.post("/enroll", status_code=202)
def enroll(payload: EnrollRequest):
    try:
        Ed25519PublicKey.from_public_bytes(base64.b64decode(payload.public_key))
    except (ValueError, binascii.Error):
        raise HTTPException(status_code=422, detail="Invalid public key") from None
    try:
        with closing(_connection()) as connection, connection:
            connection.execute(
                "INSERT INTO devices (device_id, footprint_hash, public_key, "
                "status, created_at) VALUES (?, ?, ?, 'pending', ?)",
                (
                    payload.device_id,
                    payload.footprint_hash,
                    payload.public_key,
                    time.time(),
                ),
            )
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=409, detail="Device already enrolled") from None
    except (OSError, sqlite3.Error):
        logger.error("Device enrolment failed")
        raise _unavailable() from None
    logger.info("Device enrolled as pending", extra={"device_id": payload.device_id})
    return {"device_id": payload.device_id, "status": "pending"}


@router.post("/approve")
def approve(payload: ApproverRequest):
    approver = _authorize_approver(payload)
    try:
        with closing(_connection()) as connection, connection:
            changed = connection.execute(
                "UPDATE devices SET status='approved', approved_at=?, "
                "approved_by=? WHERE device_id=? AND status='pending'",
                (time.time(), approver, payload.device_id),
            ).rowcount
    except (OSError, sqlite3.Error):
        logger.error("Device approval failed")
        raise _unavailable() from None
    if not changed:
        raise HTTPException(status_code=404, detail="No pending device found")
    logger.info("Device approved", extra={"device_id": payload.device_id})
    return {"device_id": payload.device_id, "status": "approved"}


@router.post("/revoke")
def revoke(payload: ApproverRequest):
    approver = _authorize_approver(payload)
    try:
        with closing(_connection()) as connection, connection:
            changed = connection.execute(
                "UPDATE devices SET status='revoked', revoked_at=? "
                "WHERE device_id=? AND status IN ('pending', 'approved')",
                (time.time(), payload.device_id),
            ).rowcount
            connection.execute(
                "DELETE FROM device_nonces WHERE device_id=?", (payload.device_id,)
            )
    except (OSError, sqlite3.Error):
        logger.error("Device revocation failed")
        raise _unavailable() from None
    if not changed:
        raise HTTPException(status_code=404, detail="No active device found")
    logger.warning(
        "Device revoked", extra={"device_id": payload.device_id, "revoked_by": approver}
    )
    return {"device_id": payload.device_id, "status": "revoked"}


async def require_trusted_device(request: Request) -> str:
    """Authenticate a signed request; every failure is an opaque 403."""
    try:
        device_id = await _authenticate(request)
    except DeviceNotTrusted as error:
        logger.warning("Device rejected: %s", error.reason)
        raise HTTPException(
            status_code=403,
            detail={"error_code": "DEVICE_NOT_TRUSTED"},
        ) from None
    return device_id


async def _authenticate(request: Request) -> str:
    headers = request.headers
    device_id = headers.get(protocol.HEADER_DEVICE_ID, "")
    footprint = headers.get(protocol.HEADER_FOOTPRINT, "")
    timestamp = headers.get(protocol.HEADER_TIMESTAMP, "")
    nonce = headers.get(protocol.HEADER_NONCE, "")
    signature = headers.get(protocol.HEADER_SIGNATURE, "")
    if not all((device_id, footprint, timestamp, nonce, signature)):
        raise DeviceNotTrusted("missing credentials")
    try:
        sent_at = int(timestamp)
        signature_bytes = base64.b64decode(signature, validate=True)
    except (ValueError, binascii.Error):
        raise DeviceNotTrusted("malformed credentials") from None
    body = await request.body()
    if len(body) > MAX_SIGNED_BODY:
        raise DeviceNotTrusted("body too large")
    try:
        with closing(_connection()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT footprint_hash, public_key, status FROM devices "
                "WHERE device_id=?",
                (device_id,),
            ).fetchone()
            if row is None or row[2] != "approved":
                raise DeviceNotTrusted("device not approved")
            if not hmac.compare_digest(row[0].encode(), footprint.encode()):
                raise DeviceNotTrusted("footprint mismatch")
            now = time.time()
            if abs(now - sent_at) > MAX_CLOCK_SKEW:
                raise DeviceNotTrusted("stale timestamp")
            message = protocol.signing_message(
                method=request.method,
                path=request.url.path,
                query=request.url.query,
                device_id=device_id,
                footprint_hash=footprint,
                timestamp=timestamp,
                nonce=nonce,
                body=body,
            )
            try:
                Ed25519PublicKey.from_public_bytes(base64.b64decode(row[1])).verify(
                    signature_bytes, message
                )
            except (InvalidSignature, ValueError, binascii.Error):
                raise DeviceNotTrusted("bad signature") from None
            # Only validly signed nonces are stored, so forged requests cannot
            # exhaust or pre-burn a device's nonce space.
            connection.execute("DELETE FROM device_nonces WHERE expires_at < ?", (now,))
            try:
                connection.execute(
                    "INSERT INTO device_nonces (device_id, nonce, expires_at) "
                    "VALUES (?, ?, ?)",
                    (device_id, nonce, now + NONCE_RETENTION),
                )
            except sqlite3.IntegrityError:
                raise DeviceNotTrusted("replayed nonce") from None
    except DeviceNotTrusted:
        raise
    except (OSError, sqlite3.Error):
        logger.error("Device authentication check failed")
        raise _unavailable() from None
    return device_id


@router.get("/whoami")
async def whoami(request: Request):
    device_id = await require_trusted_device(request)
    return JSONResponse({"device_id": device_id, "status": "approved"})
