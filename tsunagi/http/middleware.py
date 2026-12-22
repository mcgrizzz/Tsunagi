"""Pure ASGI: starlette's BaseHTTPMiddleware adds task-group overhead and streaming quirks."""

from __future__ import annotations

import hashlib
import json
import time
from ipaddress import ip_address
from typing import Any, Optional
from urllib.parse import urlsplit

from fastapi import HTTPException, Request
from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse, PlainTextResponse

from ..adapters import idempotency, ops, request_log
from ..adapters.events import broker
from ..adapters.settings import from_program, is_loopback_host
from ..shared.errors import ValidationError
from ..shared.permissions import (
    ADDON,
    PUBLIC,
    allows,
    current_caller,
    denied_message,
    only_reads,
    read_only,
)

# docs: opened in a browser, where custom headers can't be sent.
AUTH_EXEMPT_PATHS = {
    "/",
    "/docs",
    "/redoc",
    "/openapi.json",
    "/docs/oauth2-redirect",
    "/v1/health",
    "/v1/permissions:request",
}
PERMISSION_PATHS = {"/", "/v1/permissions:request"}
SESSION_HEADER = "Tsunagi-Session"


# Tailscale Serve adds Tailscale-User-Login and strips it from what clients send.
PROXY_HEADERS = (
    "tailscale-user-login",
    "forwarded",
    "x-forwarded-for",
    "x-forwarded-host",
    "x-real-ip",
)


def is_local_request(scope) -> bool:
    """Behind a local proxy such as Tailscale Serve the peer is always 127.0.0.1."""
    headers = Headers(scope=scope)
    if any(name in headers for name in PROXY_HEADERS):
        return False
    client = scope.get("client")
    try:
        if not client or not ip_address(client[0]).is_loopback:
            return False
    except ValueError:
        return False
    try:
        hostname = urlsplit("//" + (headers.get("host") or "")).hostname
    except ValueError:
        return False
    return hostname is not None and is_loopback_host(hostname)


LOG_ENTRY = "tsunagi.log_entry"


def log_refusal(scope: Any, why: str, **facts: Any) -> None:
    if LOG_ENTRY in scope:
        scope[LOG_ENTRY].update(refused=why, **facts)


def log_refused_site(scope: Any, settings: Any, origin: str) -> None:
    scheme, _, site = origin.partition("://")
    other = {"http": "https", "https": "http"}.get(scheme)
    if settings.is_blocked_anki_page(origin):
        log_refusal(scope, "anki_page")
    elif other and f"{other}://{site}" in (settings.get("cors_allowlist") or []):
        log_refusal(scope, "site_scheme", uses=scheme, listed=f"{other}://{site}")
    else:
        log_refusal(scope, "site" if settings.site_app(origin) is None else "site_key")


def _error_detail(body: bytes) -> Optional[str]:
    try:
        detail = json.loads(body)["detail"]
    except (ValueError, KeyError, TypeError):
        return None
    return detail if isinstance(detail, str) else None


def provided_key(scope) -> Any:
    headers = Headers(scope=scope)
    provided = headers.get("x-api-key")
    if provided is None:
        auth = headers.get("authorization", "")
        if auth.lower().startswith("bearer "):
            provided = auth[7:].strip()
    if provided is None and scope["path"] == "/v1/events":
        # Browser EventSource can't send custom headers, so for this one path the key is
        # also accepted as a query parameter.
        from urllib.parse import parse_qs

        values = parse_qs(scope.get("query_string", b"").decode()).get("api_key")
        if values:
            provided = values[0]
    return provided


class RequestLogMiddleware:
    def __init__(self, app, settings):
        self.app = app
        self.settings = settings

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = Headers(scope=scope)
        entry = {
            "time": time.time(),
            "method": scope["method"],
            "path": scope["path"],
            "origin": headers.get("origin"),
            "local": is_local_request(scope),
            "app": None,
            "action": None,
            "error": None,
            "status": None,
            "ms": None,
        }
        scope[LOG_ENTRY] = entry
        start = time.perf_counter()

        async def send_logged(message):
            if message["type"] == "http.response.start":
                entry["status"] = message["status"]
                if entry["app"] is None and scope["path"] != "/":
                    key = provided_key(scope)
                    caller = self.settings.resolve_caller(key, entry["local"])
                    request_log.set_caller(entry, caller, key)
                request_log.add(entry)
            elif entry["status"] >= 400 and not entry["error"] and not entry.get("refused"):
                detail = _error_detail(message.get("body", b""))
                if detail:
                    request_log.set_error(entry, detail)
            await send(message)

        try:
            await self.app(scope, receive, send_logged)
        except BaseException:
            if entry["status"] is None:
                entry["status"] = 500
                request_log.add(entry)
            raise
        finally:
            entry["ms"] = round((time.perf_counter() - start) * 1000, 1)


class ApiKeyAuthMiddleware:
    def __init__(self, app, settings):
        self.app = app
        self.settings = settings

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        if scope["method"] == "OPTIONS" or scope["path"] in AUTH_EXEMPT_PATHS:
            return await self.app(scope, receive, send)

        key = provided_key(scope)
        caller = self.settings.resolve_caller(
            key,
            is_local_request(scope),
            from_program(Headers(scope=scope).get("origin")),
        )
        if LOG_ENTRY in scope:
            request_log.set_caller(scope[LOG_ENTRY], caller, key)
        if caller.key is None and not caller.grants:
            log_refusal(scope, "key")
            resp = JSONResponse({"detail": "Invalid or missing API key"}, status_code=401)
            return await resp(scope, receive, send)
        token = current_caller.set(caller)
        try:
            await self.app(scope, receive, send)
        finally:
            current_caller.reset(token)


class SessionMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope["path"].startswith("/v1/"):
            return await self.app(scope, receive, send)
        session = broker.session_id
        expected = Headers(scope=scope).get("if-session")
        if expected is not None and expected != session:
            return await JSONResponse(
                {
                    "detail": (
                        "Anki restarted or switched profile since this write was first sent, so it may or "
                        "may not have happened. Check before writing again."
                    )
                },
                status_code=412,
                headers={SESSION_HEADER: session} if session else None,
            )(scope, receive, send)

        async def send_session(message):
            if message["type"] == "http.response.start" and session:
                MutableHeaders(scope=message)[SESSION_HEADER] = session
            await send(message)

        await self.app(scope, receive, send_session)


class IdempotencyMiddleware:
    OWN = frozenset({("POST", "/v1/notes"), ("POST", "/v1/media")})

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if (
            scope["type"] != "http"
            or scope["method"] in ("GET", "HEAD", "OPTIONS")
            or not scope["path"].startswith("/v1/")
            or (scope["method"], scope["path"]) in self.OWN
        ):
            return await self.app(scope, receive, send)
        key = Headers(scope=scope).get("idempotency-key")
        if not key:
            return await self.app(scope, receive, send)

        chunks, more = [], True
        while more:
            message = await receive()
            if message["type"] != "http.request":
                break
            chunks.append(message.get("body", b""))
            more = message.get("more_body", False)
        body = b"".join(chunks)
        caller = current_caller.get()
        fingerprint = hashlib.sha256(scope.get("query_string", b"") + b"\0" + body).hexdigest()
        try:
            journal = idempotency.open_journal(
                (
                    caller.name if caller else "",
                    idempotency.collection(),
                    scope["method"],
                    scope["path"],
                    key,
                ),
                fingerprint,
            )
        except ValidationError as exc:
            return await JSONResponse({"detail": str(exc)}, status_code=400)(scope, receive, send)

        replayed_body = False

        async def receive_body():
            nonlocal replayed_body
            if not replayed_body:
                replayed_body = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        async def send_marked(message):
            if message["type"] == "http.response.start" and journal.replayed:
                MutableHeaders(scope=message).append("Idempotent-Replayed", "true")
            await send(message)

        token = ops.write_journal.set(journal)
        try:
            await self.app(scope, receive_body, send_marked)
        finally:
            ops.write_journal.reset(token)
            idempotency.close_journal(journal)


async def check_route_permission(request: Request) -> None:
    extra = getattr(request.scope.get("route"), "openapi_extra", None) or {}
    permission = extra.get("x-permission")
    read_only.set(
        f"{request.method} {request.scope['route'].path} ({permission})"
        if only_reads(permission)
        else None
    )
    if permission == PUBLIC:
        return
    caller = current_caller.get()
    if caller is None:
        raise HTTPException(status_code=401, detail="Invalid or missing API key")
    if permission is None:
        raise HTTPException(status_code=403, detail="This route declares no permission")
    if permission == ADDON:
        return
    if not allows(caller.grants, permission):
        raise HTTPException(status_code=403, detail=denied_message(caller, permission))


def _host_allowed(headers: Headers, bind_host: str, allowed_hosts: Any = ()) -> bool:
    hosts = headers.getlist("host")
    if len(hosts) != 1:
        return False
    authority = hosts[0]
    if not authority or any(ord(char) <= 32 or ord(char) >= 127 for char in authority):
        return False
    try:
        parsed = urlsplit("//" + authority)
        if (
            parsed.netloc != authority
            or parsed.username is not None
            or parsed.hostname is None
            or authority.endswith(":")
        ):
            return False
        _ = parsed.port
        hostname = parsed.hostname
    except ValueError:
        return False
    if hostname == "localhost":
        return True
    if isinstance(allowed_hosts, list) and hostname.lower() in (
        str(h).strip().lower() for h in allowed_hosts
    ):
        return True
    try:
        address = ip_address(hostname)
        if address.is_loopback:
            return True
        # Rebinding needs a domain name, so a plain IP is safe to accept once
        # other devices may connect (they need an API key).
        if not is_loopback_host(bind_host):
            return True
        hostname = str(address)
    except ValueError:
        pass
    configured = str(bind_host).strip("[]").lower()
    try:
        configured = str(ip_address(configured))
    except ValueError:
        pass
    return hostname == configured


class DynamicCORSMiddleware:
    def __init__(self, app, settings):
        self.app = app
        self.settings = settings

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = Headers(scope=scope)
        # Host is a trust boundary even without Origin (same-origin GETs),
        # and before the compatibility permission handshake or CORS allowlist.
        if not _host_allowed(
            headers,
            self.settings.get("host", "127.0.0.1"),
            self.settings.get("allowed_hosts") or [],
        ):
            log_refusal(scope, "host", host=headers.get("host", "")[:100])
            return await PlainTextResponse("Disallowed Host header", status_code=403)(
                scope,
                receive,
                send,
            )
        origin = headers.get("origin")
        if origin is None:
            return await self.app(scope, receive, send)

        # Browser POSTs from our own API reference carry Origin too. They are
        # same-origin requests; the external-site allowlist does not apply.
        host = headers.get("host")
        same_origin = bool(host) and origin == f"{scope.get('scheme', 'http')}://{host}"
        asks = scope["path"] in PERMISSION_PATHS
        # A website's own app: a preflight carries no key, so its origin
        # passes; the request itself needs the app's key.
        site_app = self.settings.site_app(origin) is not None

        if scope["method"] == "OPTIONS" and "access-control-request-method" in headers:
            if same_origin or self.settings.is_origin_allowed(origin) or asks or site_app:
                resp = PlainTextResponse(
                    "OK",
                    headers={
                        "Access-Control-Allow-Origin": origin,
                        "Access-Control-Allow-Methods": "GET, POST, PUT, PATCH, DELETE, OPTIONS",
                        "Access-Control-Allow-Headers": headers.get(
                            "access-control-request-headers", "*"
                        ),
                        "Access-Control-Max-Age": "600",
                        "Vary": "Origin",
                    },
                )
            else:
                log_refused_site(scope, self.settings, origin)
                resp = PlainTextResponse(
                    "Disallowed CORS origin", status_code=403, headers={"Vary": "Origin"}
                )
            return await resp(scope, receive, send)

        allowed = same_origin or self.settings.origin_allowed_with(origin, provided_key(scope))
        if allowed or (asks and scope["method"] == "POST"):

            async def send_with_cors(message):
                if message["type"] == "http.response.start":
                    hdrs = MutableHeaders(scope=message)
                    hdrs["Access-Control-Allow-Origin"] = origin
                    hdrs["Access-Control-Expose-Headers"] = SESSION_HEADER
                    hdrs.append("Vary", "Origin")
                await send(message)

            return await self.app(scope, receive, send_with_cors)

        log_refused_site(scope, self.settings, origin)
        detail = (
            "This website has its own key in Tsunagi: send it as X-Api-Key, or ask for access again"
            if site_app
            else "Disallowed CORS origin"
        )
        resp = PlainTextResponse(detail, status_code=403, headers={"Vary": "Origin"})
        await resp(scope, receive, send)
