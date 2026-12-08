"""One-time email verification; this does not create an authenticated session."""

import hashlib
import hmac
import logging
import math
import os
import secrets
import smtplib
import sqlite3
import ssl
import time
from contextlib import closing
from email.message import EmailMessage
from pathlib import Path

from email_validator import EmailNotValidError, validate_email
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, EmailStr, Field

router = APIRouter(prefix="/auth/otp", tags=["email verification"])
logger = logging.getLogger(__name__)
OTP_LIFETIME = 600
RESEND_COOLDOWN = 60
MAX_ATTEMPTS = 5


class OTPRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr


class OTPVerification(OTPRequest):
    otp: str = Field(pattern=r"^[0-9]{6}$", strict=True)


def _secret() -> bytes:
    secret = os.getenv("AUTH_OTP_HASH_SECRET", "").encode("utf-8")
    if len(secret) < 32:
        raise HTTPException(status_code=503, detail="Email verification is unavailable")
    return secret


def _database_path() -> Path:
    configured = os.getenv("AUTH_OTP_DB_PATH")
    if configured:
        return Path(configured).expanduser().resolve()
    return Path(__file__).resolve().parents[2] / "auth_otp.db"


def _connection() -> sqlite3.Connection:
    path = _database_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_CREAT | os.O_WRONLY, 0o600)
    os.close(descriptor)
    connection = sqlite3.connect(path, timeout=15)
    try:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS auth_otp (
                email TEXT PRIMARY KEY,
                otp_hash TEXT NOT NULL,
                issued_at REAL NOT NULL,
                expires_at REAL NOT NULL,
                attempt_count INTEGER NOT NULL DEFAULT 0,
                is_verified INTEGER NOT NULL DEFAULT 0
            )
            """
        )
    except sqlite3.Error:
        connection.close()
        raise
    return connection


def _hash_otp(secret: bytes, email: str, otp: str) -> str:
    return hmac.new(secret, f"{email}:{otp}".encode(), hashlib.sha256).hexdigest()


def _smtp_configuration() -> tuple[str, int, str, str, str]:
    host = os.getenv("SMTP_HOST", "").strip()
    username = os.getenv("SMTP_USER", "").strip()
    password = os.getenv("SMTP_PASSWORD", "")
    sender = os.getenv("SMTP_FROM_EMAIL", "").strip()
    port = os.getenv("SMTP_PORT", "587").strip()
    try:
        number = int(port)
        sender = validate_email(sender, check_deliverability=False).normalized
    except (ValueError, EmailNotValidError) as error:
        raise HTTPException(
            status_code=503, detail="Email verification is unavailable"
        ) from error
    if not host or not username or not password or not 1 <= number <= 65535:
        raise HTTPException(status_code=503, detail="Email verification is unavailable")
    return host, number, username, password, sender


def _send_email(email: str, otp: str, config: tuple[str, int, str, str, str]) -> None:
    host, port, username, password, sender = config
    message = EmailMessage()
    message["From"] = sender
    message["To"] = email
    message["Subject"] = "Your email verification code"
    message.set_content(f"Your verification code is {otp}. It expires in 10 minutes.")
    with smtplib.SMTP(host, port, timeout=10) as smtp:
        smtp.starttls(context=ssl.create_default_context())
        smtp.login(username, password)
        smtp.send_message(message)


@router.post("/request")
def request_otp(payload: OTPRequest):
    secret = _secret()
    config = _smtp_configuration()
    email = str(payload.email).lower()
    try:
        with closing(_connection()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            now = time.time()
            row = connection.execute(
                "SELECT issued_at, expires_at, attempt_count FROM auth_otp "
                "WHERE email = ?",
                (email,),
            ).fetchone()
            if row:
                issued_at, expires_at, attempts = row
                retry_after = max(
                    issued_at + RESEND_COOLDOWN - now,
                    expires_at - now if attempts >= MAX_ATTEMPTS else 0,
                )
                if retry_after > 0:
                    raise HTTPException(
                        status_code=429,
                        detail="OTP request is rate-limited",
                        headers={"Retry-After": str(math.ceil(retry_after))},
                    )
                attempts = attempts if now < expires_at else 0
            else:
                attempts = 0
            otp = f"{secrets.randbelow(1_000_000):06d}"
            connection.execute(
                """
                INSERT INTO auth_otp
                    (email, otp_hash, issued_at, expires_at, attempt_count, is_verified)
                VALUES (?, ?, ?, ?, ?, 0)
                ON CONFLICT(email) DO UPDATE SET
                    otp_hash=excluded.otp_hash, issued_at=excluded.issued_at,
                    expires_at=excluded.expires_at,
                    attempt_count=excluded.attempt_count,
                    is_verified=0
                """,
                (
                    email,
                    _hash_otp(secret, email, otp),
                    now,
                    now + OTP_LIFETIME,
                    attempts,
                ),
            )
            _send_email(email, otp, config)
    except (smtplib.SMTPException, OSError, sqlite3.Error):
        logger.error("Email verification request failed")
        raise HTTPException(
            status_code=503, detail="Email verification is unavailable"
        ) from None
    return {"status": "sent", "expires_in": OTP_LIFETIME}


def check_otp(email: str, otp: str) -> None:
    """Consume a valid OTP once; raise the HTTP error for any other outcome."""
    secret = _secret()
    email = email.lower()
    outcome = "invalid"
    try:
        with closing(_connection()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            now = time.time()
            row = connection.execute(
                "SELECT otp_hash, expires_at, attempt_count, is_verified "
                "FROM auth_otp WHERE email = ?",
                (email,),
            ).fetchone()
            if row:
                otp_hash, expires_at, attempts, verified = row
                if verified:
                    outcome = "invalid"
                elif now >= expires_at:
                    outcome = "expired"
                elif attempts >= MAX_ATTEMPTS:
                    outcome = "locked"
                elif hmac.compare_digest(otp_hash, _hash_otp(secret, email, otp)):
                    connection.execute(
                        "UPDATE auth_otp SET is_verified=1 WHERE email=?", (email,)
                    )
                    outcome = "verified"
                else:
                    attempts += 1
                    connection.execute(
                        "UPDATE auth_otp SET attempt_count=? WHERE email=?",
                        (attempts, email),
                    )
                    outcome = "locked" if attempts >= MAX_ATTEMPTS else "invalid"
    except (OSError, sqlite3.Error):
        logger.error("Email verification check failed")
        raise HTTPException(
            status_code=503, detail="Email verification is unavailable"
        ) from None
    if outcome == "verified":
        return
    if outcome == "expired":
        raise HTTPException(status_code=410, detail="OTP expired")
    if outcome == "locked":
        raise HTTPException(
            status_code=429, detail="OTP locked after too many attempts"
        )
    raise HTTPException(status_code=400, detail="Invalid OTP")


@router.post("/verify")
def verify_otp(payload: OTPVerification):
    check_otp(str(payload.email), payload.otp)
    return {"status": "verified"}
