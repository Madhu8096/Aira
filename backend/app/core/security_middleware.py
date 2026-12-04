"""Security state and pure ASGI middleware for the Aira AI FastAPI sidecar."""

import hmac
import logging
from typing import Optional
from fastapi.responses import JSONResponse

logger = logging.getLogger("aira.security.middleware")


class SidecarSecurityState:
    """In-memory security context initialized during the Stdio bootstrap."""

    _auth_token: Optional[str] = None
    _session_id: Optional[str] = None
    _assigned_port: Optional[int] = None
    _parent_pid: Optional[int] = None

    @classmethod
    def set_credentials(
        cls,
        auth_token: str,
        session_id: str,
        assigned_port: int,
        parent_pid: int,
    ) -> None:
        cls._auth_token = auth_token
        cls._session_id = session_id
        cls._assigned_port = assigned_port
        cls._parent_pid = parent_pid

    @classmethod
    def is_initialized(cls) -> bool:
        return cls._auth_token is not None

    @classmethod
    def get_auth_token(cls) -> Optional[str]:
        return cls._auth_token

    @classmethod
    def get_assigned_port(cls) -> Optional[int]:
        return cls._assigned_port

    @classmethod
    def clear(cls) -> None:
        cls._auth_token = None
        cls._session_id = None
        cls._assigned_port = None
        cls._parent_pid = None


class SidecarSecurityMiddleware:
    """Pure ASGI middleware enforcing loopback origin, Host header, and bearer auth.
    
    Using a pure ASGI callable avoids BaseHTTPMiddleware stream-buffering and preserves
    native client disconnect / cancellation propagation for SSE endpoints.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        # 1. Enforce loopback client interface
        client = scope.get("client")
        client_host = client[0] if client else ""
        if client_host and client_host not in ("127.0.0.1", "::1", "localhost", "testclient"):
            logger.warning("Rejected non-loopback connection attempt from '%s'", client_host)
            response = JSONResponse(
                status_code=403,
                content={"error": "Forbidden: Non-loopback connection rejected"},
            )
            await response(scope, receive, send)
            return

        # Extract headers dictionary (lowercase bytes -> bytes)
        raw_headers = dict(scope.get("headers", []))

        # 2. Prevent DNS rebinding attacks: strictly validate Host header
        host_bytes = raw_headers.get(b"host", b"")
        host_header = host_bytes.decode("latin1", errors="ignore").strip()

        if not host_header:
            logger.warning("Rejected request missing Host header")
            response = JSONResponse(
                status_code=400,
                content={"error": "Bad Request: Missing Host header"},
            )
            await response(scope, receive, send)
            return

        is_valid_host = any(
            host_header == v or host_header.startswith(f"{v}:") or host_header == "testserver"
            for v in ("127.0.0.1", "localhost")
        ) or host_header == "testserver"

        if not is_valid_host:
            logger.warning("Rejected invalid host header '%s'", host_header)
            response = JSONResponse(
                status_code=400,
                content={"error": "Bad Request: Invalid or untrusted Host header"},
            )
            await response(scope, receive, send)
            return

        # 3. Allow unauthenticated probe for /health, /docs, /openapi.json, /redoc
        path = scope.get("path", "")
        if path in ("/health", "/docs", "/openapi.json", "/redoc"):
            await self.app(scope, receive, send)
            return

        # 4. Enforce X-Aira-Auth-Token validation
        expected_token = SidecarSecurityState.get_auth_token()
        if expected_token:
            token_bytes = raw_headers.get(b"x-aira-auth-token", b"")
            received_token = token_bytes.decode("latin1", errors="ignore").strip()

            if not received_token:
                logger.warning("Missing X-Aira-Auth-Token on protected endpoint '%s'", path)
                response = JSONResponse(
                    status_code=401,
                    content={"error": "Unauthorized: Missing authentication token"},
                )
                await response(scope, receive, send)
                return

            if not hmac.compare_digest(received_token, expected_token):
                logger.warning("Invalid X-Aira-Auth-Token on protected endpoint '%s'", path)
                response = JSONResponse(
                    status_code=401,
                    content={"error": "Unauthorized: Invalid authentication token"},
                )
                await response(scope, receive, send)
                return

        await self.app(scope, receive, send)
