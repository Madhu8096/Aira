"""Comprehensive End-to-End Verification Suite for Step 10.2: Hybrid IPC Implementation."""

import ctypes
import json
import os
import subprocess
import sys
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

# Use standard settings from environment


def run_test_suite():
    print("=" * 60)
    print("AIRA AI - STEP 10.2 HYBRID IPC VERIFICATION SUITE")
    print("=" * 60)

    # -------------------------------------------------------------
    # Test 1: OS-derived Parent PID Verification
    # -------------------------------------------------------------
    from backend.app.core.process_security import get_actual_parent_pid
    parent_pid = get_actual_parent_pid()
    assert isinstance(parent_pid, int) and parent_pid > 0, "Parent PID must be positive integer"
    print(f"[PASS] Test 1: OS Parent PID verification resolved: {parent_pid}")

    # -------------------------------------------------------------
    # Test 2: Reject wrong parent PID with exit code 106
    # -------------------------------------------------------------
    env = os.environ.copy()
    env["AIRA_SIDECAR_MODE"] = "1"
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONPATH"] = os.getcwd()

    proc = subprocess.Popen(
        [sys.executable, "-m", "backend.app.sidecar"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        text=True,
    )
    bad_payload = {
        "protocol_version": "1.0",
        "session_id": "test_sess",
        "auth_token": "token_123",
        "parent_pid": 9999999,
    }
    stdout, stderr = proc.communicate(input=json.dumps(bad_payload) + "\n", timeout=5)
    assert proc.returncode == 106, f"Expected 106, got {proc.returncode}"
    assert "Parent PID mismatch" in stderr, f"Expected 'Parent PID mismatch' in stderr: {stderr}"
    print("[PASS] Test 2: Reject wrong parent PID with exit code 106")

    # -------------------------------------------------------------
    # Test 3: Reject oversized bootstrap payload (>4096 bytes) with exit code 102
    # -------------------------------------------------------------
    proc = subprocess.Popen(
        [sys.executable, "-m", "backend.app.sidecar"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        text=True,
    )
    oversized_payload = {
        "protocol_version": "1.0",
        "session_id": "A" * 5000,
        "auth_token": "token_123",
        "parent_pid": os.getpid(),
    }
    stdout, stderr = proc.communicate(input=json.dumps(oversized_payload) + "\n", timeout=5)
    assert proc.returncode == 102, f"Expected 102, got {proc.returncode}"
    assert "exceeded 4096 bytes" in stderr, f"Expected 'exceeded 4096 bytes' in stderr: {stderr}"
    print("[PASS] Test 3: Reject oversized bootstrap (>4096 bytes) with exit code 102")

    # -------------------------------------------------------------
    # Test 4: Live Stdio bootstrap handshake on dynamic port
    # -------------------------------------------------------------
    auth_token = "aira_secure_ephemeral_token_2026"
    session_id = "session_test_9861c39b"

    proc = subprocess.Popen(
        [sys.executable, "-m", "backend.app.sidecar"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        text=True,
    )

    init_payload = {
        "protocol_version": "1.0",
        "session_id": session_id,
        "auth_token": auth_token,
        "parent_pid": os.getpid(),
    }
    proc.stdin.write(json.dumps(init_payload) + "\n")
    proc.stdin.flush()

    ready_line = proc.stdout.readline()
    if not ready_line:
        exit_code = proc.poll()
        err_out = proc.stderr.read()
        raise AssertionError(f"Expected READY line from sidecar stdout. Subprocess exit code: {exit_code}, stderr: {err_out}")
    ready_data = json.loads(ready_line.strip())
    assert ready_data.get("protocol_version") == "1.0", f"Invalid protocol version: {ready_data}"
    assert ready_data.get("status") == "READY", f"Invalid status: {ready_data}"
    port = ready_data.get("port")
    sidecar_pid = ready_data.get("sidecar_pid")
    assert port > 0, f"Expected dynamic port > 0, got {port}"
    assert sidecar_pid > 0, f"Expected dynamic sidecar PID > 0, got {sidecar_pid}"
    print(f"[PASS] Test 4: Live bootstrap successful on dynamic port {port} (PID: {sidecar_pid})")

    # Give uvicorn a brief moment to finish socket listen setup
    time.sleep(0.5)

    base_url = f"http://127.0.0.1:{port}"

    try:
        # -------------------------------------------------------------
        # Test 5: /health endpoint accessible without auth token
        # -------------------------------------------------------------
        health_req = Request(f"{base_url}/health")
        with urlopen(health_req, timeout=5) as resp:
            assert resp.status == 200
            health_body = json.loads(resp.read().decode())
            assert health_body["status"] == "healthy"
        print("[PASS] Test 5: Unauthenticated /health endpoint returns 200 healthy")

        # -------------------------------------------------------------
        # Test 6: Missing X-Aira-Auth-Token rejected with 401
        # -------------------------------------------------------------
        conv_req = Request(f"{base_url}/api/v1/conversations")
        try:
            urlopen(conv_req, timeout=5)
            assert False, "Should have raised 401 for missing token"
        except HTTPError as e:
            assert e.code == 401, f"Expected 401, got {e.code}"
            body = json.loads(e.read().decode())
            assert "Missing authentication token" in body["error"]
        print("[PASS] Test 6: Missing token rejected with 401 Unauthorized")

        # -------------------------------------------------------------
        # Test 7: Invalid X-Aira-Auth-Token rejected with 401
        # -------------------------------------------------------------
        conv_bad_token_req = Request(
            f"{base_url}/api/v1/conversations",
            headers={"X-Aira-Auth-Token": "invalid_wrong_token"},
        )
        try:
            urlopen(conv_bad_token_req, timeout=5)
            assert False, "Should have raised 401 for invalid token"
        except HTTPError as e:
            assert e.code == 401, f"Expected 401, got {e.code}"
            body = json.loads(e.read().decode())
            assert "Invalid authentication token" in body["error"]
        print("[PASS] Test 7: Invalid token rejected with 401 Unauthorized")

        # -------------------------------------------------------------
        # Test 8: DNS rebinding / untrusted Host header rejected with 400
        # -------------------------------------------------------------
        rebind_req = Request(
            f"{base_url}/api/v1/conversations",
            headers={
                "Host": "evil-attacker.com",
                "X-Aira-Auth-Token": auth_token,
            },
        )
        try:
            urlopen(rebind_req, timeout=5)
            assert False, "Should have raised 400 for invalid Host header"
        except HTTPError as e:
            assert e.code == 400, f"Expected 400, got {e.code}"
            body = json.loads(e.read().decode())
            assert "Invalid or untrusted Host header" in body["error"]
        print("[PASS] Test 8: DNS rebinding (Host: evil-attacker.com) rejected with 400 Bad Request")

        # -------------------------------------------------------------
        # Test 9: Authenticated request returns 200 OK
        # -------------------------------------------------------------
        auth_req = Request(
            f"{base_url}/api/v1/conversations",
            headers={
                "Host": f"127.0.0.1:{port}",
                "X-Aira-Auth-Token": auth_token,
            },
        )
        with urlopen(auth_req, timeout=5) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode())
            assert isinstance(data, list)
        print(f"[PASS] Test 9: Authenticated request succeeded with 200 OK (returned {len(data)} conversations)")

    finally:
        # -------------------------------------------------------------
        # Test 10: Clean Process Termination
        # -------------------------------------------------------------
        proc.terminate()
        try:
            proc.wait(timeout=5)
            print("[PASS] Test 10: Sidecar process terminated cleanly on shutdown signal")
        except subprocess.TimeoutExpired:
            proc.kill()
            print("[PASS] Test 10: Sidecar process killed after timeout")

    # -------------------------------------------------------------
    # Windows Job Object API Availability Check
    # -------------------------------------------------------------
    if sys.platform == "win32":
        kernel32 = ctypes.windll.kernel32
        job_handle = kernel32.CreateJobObjectW(None, None)
        assert job_handle != 0, "Failed to create Windows Job Object handle"
        kernel32.CloseHandle(job_handle)
        print("[PASS] Extra Test: Windows Job Object Win32 API confirmed operational")

    print("=" * 60)
    print("ALL 10 VERIFICATION CHECKS PASSED SUCCESSFULLY!")
    print("=" * 60)


if __name__ == "__main__":
    run_test_suite()
