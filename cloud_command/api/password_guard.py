"""Reject every attempt to add, set, store or change a password."""

import json
import re
from typing import Any
from urllib.parse import parse_qsl, unquote

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, model_validator
from starlette.types import ASGIApp, Message, Receive, Scope, Send

ERROR_CODE = "PASSWORD_AUTH_DISABLED"
MAX_BODY_BYTES = 1_048_576
SHORT_NAMES = {"passwd", "pwd", "pass", "passphrase"}
PASSWORD_PATH = re.compile(r"^/+auth/+password", re.IGNORECASE)


class PasswordAuthDisabled(Exception):
    """Raised when a request carries a password field."""


def is_password_name(name: Any) -> bool:
    normalized = re.sub(r"[^a-z0-9]", "", str(name).lower())
    return "password" in normalized or normalized in SHORT_NAMES


def contains_password_field(value: Any) -> bool:
    if isinstance(value, dict):
        return any(
            is_password_name(key) or contains_password_field(item)
            for key, item in value.items()
        )
    if isinstance(value, list):
        return any(contains_password_field(item) for item in value)
    return False


class PasswordFreeModel(BaseModel):
    """Base model whose validation fails closed on any password-like field."""

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="before")
    @classmethod
    def _reject_passwords(cls, data: Any) -> Any:
        if contains_password_field(data):
            raise PasswordAuthDisabled
        return data


def _rejection() -> JSONResponse:
    return JSONResponse(
        status_code=403,
        content={
            "error_code": ERROR_CODE,
            "detail": "Passwords are disabled; use hardware device trust.",
        },
    )


def _body_has_password(body: bytes, content_type: str) -> bool:
    if "json" in content_type:
        try:
            return contains_password_field(json.loads(body or b"null"))
        except (ValueError, RecursionError):
            return b"password" in body.lower()
    if "x-www-form-urlencoded" in content_type:
        text = body.decode("utf-8", errors="ignore")
        return any(is_password_name(key) for key, _ in parse_qsl(text))
    return b"password" in body.lower()


class PasswordRejectionMiddleware:
    """Pure ASGI middleware so the buffered body can be replayed downstream."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = unquote(scope.get("path", ""))
        query = parse_qsl(scope.get("query_string", b"").decode("latin-1"))
        if PASSWORD_PATH.match(path) or any(is_password_name(k) for k, _ in query):
            await _rejection()(scope, receive, send)
            return
        headers = {k.lower(): v for k, v in scope.get("headers", [])}
        content_type = headers.get(b"content-type", b"").decode("latin-1").lower()
        messages: list[Message] = []
        body = b""
        more = True
        while more:
            message = await receive()
            messages.append(message)
            if message["type"] != "http.request":
                break
            body += message.get("body", b"")
            more = message.get("more_body", False)
            if len(body) > MAX_BODY_BYTES:
                response = JSONResponse(
                    status_code=413, content={"detail": "Request body too large"}
                )
                await response(scope, receive, send)
                return
        if _body_has_password(body, content_type):
            await _rejection()(scope, receive, send)
            return
        replay = iter(messages)

        async def replayed() -> Message:
            try:
                return next(replay)
            except StopIteration:
                return await receive()

        await self.app(scope, replayed, send)


def install(app: FastAPI) -> None:
    app.add_middleware(PasswordRejectionMiddleware)

    @app.exception_handler(PasswordAuthDisabled)
    async def _handle(request: Request, error: PasswordAuthDisabled):
        return _rejection()
