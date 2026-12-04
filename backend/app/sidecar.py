"""Aira AI Sidecar Server Launcher with Secure Stdio Bootstrap."""

import json
import os
import sys
from typing import Optional
import uvicorn

from backend.app.core.process_security import get_actual_parent_pid, verify_os_parent_pid
from backend.app.core.security_middleware import SidecarSecurityState
from backend.app.main import app

MAX_BOOTSTRAP_LINE_LENGTH = 4096


def run_stdio_bootstrap() -> tuple[str, str, int]:
    """Execute the secure Stdio bootstrap handshake with the Tauri host."""
    # Read single-line JSON configuration from stdin
    line = sys.stdin.readline()
    if not line:
        sys.stderr.write("FATAL: Stdin closed before handshake completed\n")
        sys.stderr.flush()
        sys.exit(101)

    if len(line.encode("utf-8")) > MAX_BOOTSTRAP_LINE_LENGTH:
        sys.stderr.write("FATAL: Bootstrap message exceeded 4096 bytes\n")
        sys.stderr.flush()
        sys.exit(102)

    try:
        data = json.loads(line.strip())
    except json.JSONDecodeError as exc:
        sys.stderr.write(f"FATAL: Malformed JSON in bootstrap message: {exc}\n")
        sys.stderr.flush()
        sys.exit(103)

    protocol_version = data.get("protocol_version")
    if protocol_version != "1.0":
        sys.stderr.write(f"FATAL: Unsupported protocol version '{protocol_version}'\n")
        sys.stderr.flush()
        sys.exit(104)

    auth_token = data.get("auth_token")
    session_id = data.get("session_id")
    parent_pid = data.get("parent_pid")

    if not auth_token or not session_id or parent_pid is None:
        sys.stderr.write("FATAL: Missing required bootstrap parameters\n")
        sys.stderr.flush()
        sys.exit(105)

    # Validate parent PID against OS-derived value
    if not verify_os_parent_pid(int(parent_pid)):
        actual_parent_pid = get_actual_parent_pid()
        sys.stderr.write(
            f"FATAL: Parent PID mismatch. Provided={parent_pid}, OS={actual_parent_pid}\n"
        )
        sys.stderr.flush()
        sys.exit(106)

    return auth_token, session_id, int(parent_pid)


def main() -> None:
    """Bootstrap and start the sidecar server."""
    # Force unbuffered output so protocol messages flush immediately
    os.environ["PYTHONUNBUFFERED"] = "1"

    # Check if running in standalone/dev mode vs sidecar mode
    is_sidecar_mode = os.environ.get("AIRA_SIDECAR_MODE", "0") == "1"

    auth_token = None
    session_id = None
    parent_pid = None

    if is_sidecar_mode:
        auth_token, session_id, parent_pid = run_stdio_bootstrap()

    # Determine dynamic port
    config = uvicorn.Config(
        app=app,
        host="127.0.0.1",
        port=0,
        log_level="warning",
        access_log=False,
    )
    server = uvicorn.Server(config)

    # Pre-bind the socket to learn the OS-assigned ephemeral port
    sock = config.bind_socket()
    assigned_port = sock.getsockname()[1]

    if is_sidecar_mode and auth_token and session_id and parent_pid is not None:
        SidecarSecurityState.set_credentials(
            auth_token=auth_token,
            session_id=session_id,
            assigned_port=assigned_port,
            parent_pid=parent_pid,
        )

        # Emit the single structured READY frame strictly on stdout
        ready_payload = {
            "protocol_version": "1.0",
            "status": "READY",
            "port": assigned_port,
            "sidecar_pid": os.getpid(),
        }
        sys.stdout.write(json.dumps(ready_payload) + "\n")
        sys.stdout.flush()

    # Run the server on the bound socket
    server.run(sockets=[sock])


if __name__ == "__main__":
    main()
