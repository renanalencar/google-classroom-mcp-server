#!/usr/bin/env python3
"""Local stdio-to-HTTP MCP proxy for Google Classroom MCP with automatic OAuth refresh."""

from __future__ import annotations

import argparse
import base64
import hashlib
import http.server
import json
import os
import secrets
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path
from typing import Callable

DEFAULT_MCP_URL = "https://classroommcp.googleapis.com/mcp/v1"
TOKEN_URL = "https://oauth2.googleapis.com/token"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"

CLASSROOM_SCOPES = [
    "https://www.googleapis.com/auth/classroom.addons.student",
    "https://www.googleapis.com/auth/classroom.addons.teacher",
    "https://www.googleapis.com/auth/classroom.announcements",
    "https://www.googleapis.com/auth/classroom.announcements.readonly",
    "https://www.googleapis.com/auth/classroom.courses",
    "https://www.googleapis.com/auth/classroom.courses.readonly",
    "https://www.googleapis.com/auth/classroom.coursework.me",
    "https://www.googleapis.com/auth/classroom.student-submissions.me.readonly",
    "https://www.googleapis.com/auth/classroom.coursework.students",
    "https://www.googleapis.com/auth/classroom.student-submissions.students.readonly",
    "https://www.googleapis.com/auth/classroom.courseworkmaterials",
    "https://www.googleapis.com/auth/classroom.courseworkmaterials.readonly",
    "https://www.googleapis.com/auth/classroom.guardianlinks.me.readonly",
    "https://www.googleapis.com/auth/classroom.guardianlinks.students",
    "https://www.googleapis.com/auth/classroom.guardianlinks.students.readonly",
    "https://www.googleapis.com/auth/classroom.profile.emails",
    "https://www.googleapis.com/auth/classroom.profile.photos",
    "https://www.googleapis.com/auth/classroom.push-notifications",
    "https://www.googleapis.com/auth/classroom.rosters",
    "https://www.googleapis.com/auth/classroom.rosters.readonly",
    "https://www.googleapis.com/auth/classroom.topics",
    "https://www.googleapis.com/auth/classroom.topics.readonly",
]


def load_env(env_path: Path) -> dict[str, str]:
    """Parse KEY=VALUE pairs from a .env file without modifying os.environ."""
    values: dict[str, str] = {}
    if not env_path.exists():
        return values
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        values[key.strip()] = val.strip().strip("\"'")
    return values


def update_env_token(env_path: Path, key: str, value: str) -> None:
    """Update or append a single KEY=VALUE entry in the .env file."""
    env_path.parent.mkdir(parents=True, exist_ok=True)
    lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
    updated = False
    new_lines: list[str] = []
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            k, _ = stripped.split("=", 1)
            if k.strip() == key:
                new_lines.append(f"{key}={value}")
                updated = True
                continue
        new_lines.append(line)
    if not updated:
        new_lines.append(f"{key}={value}")
    env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")


def find_client_secret(explicit_path: str | None, search_root: Path | None = None) -> Path:
    """Locate a Google OAuth client_secret_*.json file."""
    if explicit_path:
        path = Path(explicit_path).expanduser().resolve()
        if not path.exists():
            raise FileNotFoundError(f"Client secret file not found: {path}")
        return path

    root = search_root or Path.cwd()
    for directory in (root / ".secrets", root):
        matches = sorted(directory.glob("client_secret_*.json"))
        if matches:
            return matches[0]
    raise FileNotFoundError(
        f"No client_secret_*.json found in {root / '.secrets'} or {root}. "
        "Pass --client-secret PATH."
    )


def post_token_request(params: dict[str, str], token_uri: str = TOKEN_URL) -> dict:
    """POST a form-encoded request to Google's OAuth token endpoint."""
    body = urllib.parse.urlencode(params).encode("utf-8")
    req = urllib.request.Request(
        token_uri,
        data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"OAuth token request failed ({exc.code}): {err_body}") from exc


def start_loopback_server(
    expected_state: str, host: str = "127.0.0.1", port: int = 0
) -> tuple[str, Callable[[int], str]]:
    """Start a one-shot local HTTP server to capture the OAuth authorization code."""
    result: dict[str, str] = {}
    done = threading.Event()

    class CallbackHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            parsed = urllib.parse.urlparse(self.path)
            qs = urllib.parse.parse_qs(parsed.query)
            if "error" in qs:
                result["error"] = qs["error"][0]
                body = f"OAuth error: {result['error']}".encode("utf-8")
            elif qs.get("state", [None])[0] != expected_state:
                result["error"] = "state_mismatch"
                body = b"OAuth error: state mismatch."
            elif "code" in qs:
                result["code"] = qs["code"][0]
                body = b"Authorization complete. You may close this tab and return to the terminal."
            else:
                self.send_response(404)
                self.end_headers()
                return

            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            done.set()

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

    server = http.server.HTTPServer((host, port), CallbackHandler)
    actual_port = server.server_address[1]
    redirect_uri = f"http://{host}:{actual_port}"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def wait_for_code(timeout: int = 300) -> str:
        try:
            if not done.wait(timeout):
                raise RuntimeError("Timed out waiting for OAuth callback.")
            if "error" in result:
                raise RuntimeError(f"OAuth authorization failed: {result['error']}")
            return result["code"]
        finally:
            server.shutdown()
            server.server_close()

    return redirect_uri, wait_for_code


def extract_auth_code(raw_input: str) -> str:
    """Extract an OAuth authorization code from either a full redirect URL or raw code."""
    text = raw_input.strip()
    if "://" in text or "code=" in text:
        parsed = urllib.parse.urlparse(text)
        qs = urllib.parse.parse_qs(parsed.query)
        if "code" in qs and qs["code"]:
            return qs["code"][0]
    return text


def login_with_client_secret(
    env_path: Path,
    client_secret_path: str | None = None,
    force_loopback: bool = False,
    open_browser: bool = True,
) -> None:
    """Run OAuth 2.0 authorization using client_secret_*.json and save tokens to .env."""
    secret_file = find_client_secret(client_secret_path)
    raw = json.loads(secret_file.read_text(encoding="utf-8"))
    client_type = "installed" if "installed" in raw else "web"
    cfg = raw.get(client_type) or {}

    client_id = cfg["client_id"]
    client_secret = cfg["client_secret"]
    auth_uri = cfg.get("auth_uri", AUTH_URL)
    token_uri = cfg.get("token_uri", TOKEN_URL)
    redirect_uris: list[str] = cfg.get("redirect_uris") or []

    local_uri = next(
        (u for u in redirect_uris if u.startswith(("http://localhost", "http://127.0.0.1"))),
        None,
    )
    use_loopback = force_loopback or client_type == "installed" or local_uri is not None

    state = secrets.token_urlsafe(24)
    code_verifier = secrets.token_urlsafe(64)
    code_challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(code_verifier.encode("ascii")).digest())
        .rstrip(b"=")
        .decode("ascii")
    )

    wait_for_code: Callable[[int], str] | None = None
    if use_loopback:
        parsed_local = urllib.parse.urlparse(local_uri) if local_uri else None
        host = parsed_local.hostname if parsed_local and parsed_local.hostname else "127.0.0.1"
        port = parsed_local.port if parsed_local and parsed_local.port else 0
        redirect_uri, wait_for_code = start_loopback_server(state, host=host, port=port)
    elif redirect_uris:
        redirect_uri = redirect_uris[0]
    else:
        raise RuntimeError(f"No redirect_uris configured in {secret_file}")

    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": " ".join(CLASSROOM_SCOPES),
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "true",
        "state": state,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
    }
    full_auth_url = f"{auth_uri}?{urllib.parse.urlencode(params)}"

    print(f"Using client config: {secret_file}")
    print(f"Open this URL to authorize Google Classroom MCP:\n\n{full_auth_url}\n")
    if open_browser:
        webbrowser.open(full_auth_url)

    if wait_for_code is not None:
        print(f"Waiting for OAuth callback on {redirect_uri} ...")
        code = wait_for_code(300)
    else:
        print(f"After authorizing, Google will redirect to: {redirect_uri}")
        pasted = input("Paste the full redirected URL (or the 'code' parameter): ")
        code = extract_auth_code(pasted)
        if not code:
            raise RuntimeError("No authorization code provided.")

    token_data = post_token_request(
        {
            "client_id": client_id,
            "client_secret": client_secret,
            "code": code,
            "code_verifier": code_verifier,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
        },
        token_uri=token_uri,
    )

    access_token = token_data.get("access_token")
    refresh_token = token_data.get("refresh_token")
    if not access_token:
        raise RuntimeError(f"OAuth response missing access_token: {token_data}")

    update_env_token(env_path, "GOOGLE_OAUTH_CLIENT_ID", client_id)
    update_env_token(env_path, "GOOGLE_OAUTH_CLIENT_SECRET", client_secret)
    update_env_token(env_path, "GOOGLE_OAUTH_ACCESS_TOKEN", access_token)
    if refresh_token:
        update_env_token(env_path, "GOOGLE_OAUTH_REFRESH_TOKEN", refresh_token)
        print(f"Saved GOOGLE_OAUTH_REFRESH_TOKEN and GOOGLE_OAUTH_ACCESS_TOKEN to {env_path}")
    else:
        print(
            f"Saved GOOGLE_OAUTH_ACCESS_TOKEN to {env_path}, "
            "but Google did not return a refresh_token (revoke prior app access and retry)."
        )


class TokenManager:
    """Manages OAuth2 access token retrieval and automatic refresh via refresh_token."""

    def __init__(self, env_path: Path) -> None:
        self.env_path = env_path
        self.env = load_env(env_path)
        self.access_token = os.environ.get("GOOGLE_OAUTH_ACCESS_TOKEN") or self.env.get(
            "GOOGLE_OAUTH_ACCESS_TOKEN", ""
        )
        self.expires_at = 0.0

    def _get_setting(self, key: str, default: str = "") -> str:
        return os.environ.get(key) or self.env.get(key, default)

    @property
    def mcp_url(self) -> str:
        return self._get_setting("CLASSROOM_MCP_URL", DEFAULT_MCP_URL)

    def refresh(self) -> str:
        """Exchange the refresh token for a fresh access token and persist it to .env."""
        self.env = load_env(self.env_path)
        client_id = self._get_setting("GOOGLE_OAUTH_CLIENT_ID")
        client_secret = self._get_setting("GOOGLE_OAUTH_CLIENT_SECRET")
        refresh_token = self._get_setting("GOOGLE_OAUTH_REFRESH_TOKEN")
        if not (client_id and client_secret and refresh_token):
            raise RuntimeError(
                "Missing GOOGLE_OAUTH_CLIENT_ID, GOOGLE_OAUTH_CLIENT_SECRET, or "
                "GOOGLE_OAUTH_REFRESH_TOKEN. Run with --login first."
            )

        data = post_token_request(
            {
                "client_id": client_id,
                "client_secret": client_secret,
                "refresh_token": refresh_token,
                "grant_type": "refresh_token",
            }
        )

        token = data.get("access_token")
        if not token:
            raise RuntimeError(f"OAuth response missing access_token: {data}")

        expires_in = int(data.get("expires_in", 3600))
        self.access_token = token
        self.expires_at = time.time() + max(expires_in - 60, 30)
        if self.env_path.exists():
            update_env_token(self.env_path, "GOOGLE_OAUTH_ACCESS_TOKEN", token)
        return token

    def get_token(self, force_refresh: bool = False) -> str:
        """Return a valid access token, refreshing if expired or forced."""
        if force_refresh or not self.access_token or time.time() >= self.expires_at:
            if self._get_setting("GOOGLE_OAUTH_REFRESH_TOKEN"):
                return self.refresh()
        return self.access_token


def write_stdout(message: dict) -> None:
    """Write a single JSON-RPC message line to stdout."""
    sys.stdout.write(json.dumps(message, separators=(",", ":")) + "\n")
    sys.stdout.flush()


def make_error_response(req_id: object, code: int, message: str) -> dict:
    """Build a JSON-RPC 2.0 error response."""
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": code, "message": message},
    }


def forward_request(
    raw_line: str,
    tokens: TokenManager,
    session_state: dict[str, str | None],
) -> None:
    """Forward one JSON-RPC line to the remote Classroom MCP HTTP endpoint."""
    try:
        msg = json.loads(raw_line)
    except json.JSONDecodeError as exc:
        sys.stderr.write(f"Invalid JSON on stdin: {exc}\n")
        return

    req_id = msg.get("id")
    is_notification = "id" not in msg or req_id is None

    for attempt in range(2):
        token = tokens.get_token(force_refresh=(attempt == 1))
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "Authorization": f"Bearer {token}",
        }
        if session_state.get("session_id"):
            headers["Mcp-Session-Id"] = session_state["session_id"]  # type: ignore[assignment]

        req = urllib.request.Request(
            tokens.mcp_url,
            data=raw_line.encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                sid = resp.headers.get("Mcp-Session-Id")
                if sid:
                    session_state["session_id"] = sid
                content_type = (resp.headers.get("Content-Type") or "").lower()
                raw_resp = resp.read().decode("utf-8", errors="replace").strip()

                if not raw_resp:
                    return
                if "text/event-stream" in content_type:
                    for sse_line in raw_resp.splitlines():
                        if sse_line.startswith("data:"):
                            payload = sse_line[5:].strip()
                            if payload and payload != "[DONE]":
                                write_stdout(json.loads(payload))
                    return

                write_stdout(json.loads(raw_resp))
                return

        except urllib.error.HTTPError as exc:
            if exc.code == 401 and attempt == 0:
                exc.read()
                continue
            err_text = exc.read().decode("utf-8", errors="replace")
            if not is_notification:
                write_stdout(
                    make_error_response(req_id, -32000, f"HTTP {exc.code}: {err_text}")
                )
            else:
                sys.stderr.write(f"Notification HTTP {exc.code}: {err_text}\n")
            return
        except Exception as exc:
            if not is_notification:
                write_stdout(make_error_response(req_id, -32000, str(exc)))
            else:
                sys.stderr.write(f"Proxy error: {exc}\n")
            return


def resolve_env_path(cli_env: str | None) -> Path:
    """Resolve the .env file path from --env, CLASSROOM_MCP_ENV, or current directory."""
    if cli_env:
        return Path(cli_env).expanduser().resolve()
    if os.environ.get("CLASSROOM_MCP_ENV"):
        return Path(os.environ["CLASSROOM_MCP_ENV"]).expanduser().resolve()
    return Path.cwd() / ".env"


def parse_args(argv: list[str]) -> argparse.Namespace:
    """Parse CLI arguments for proxy, refresh, and OAuth login modes."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--env",
        help="Path to .env file (defaults to CLASSROOM_MCP_ENV or ./.env).",
    )
    parser.add_argument(
        "--refresh",
        action="store_true",
        help="Refresh GOOGLE_OAUTH_ACCESS_TOKEN in .env using GOOGLE_OAUTH_REFRESH_TOKEN.",
    )
    parser.add_argument(
        "--login",
        "--auth",
        action="store_true",
        help="Generate a new GOOGLE_OAUTH_REFRESH_TOKEN and access token from client_secret_*.json.",
    )
    parser.add_argument(
        "--client-secret",
        help="Path to client_secret_*.json (defaults to .secrets/client_secret_*.json or ./client_secret_*.json).",
    )
    parser.add_argument(
        "--loopback",
        action="store_true",
        help="Force a local http://127.0.0.1 callback server during --login.",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Print the OAuth URL without opening a web browser during --login.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    env_path = resolve_env_path(args.env)

    if args.login:
        login_with_client_secret(
            env_path=env_path,
            client_secret_path=args.client_secret,
            force_loopback=args.loopback,
            open_browser=not args.no_browser,
        )
        return 0

    tokens = TokenManager(env_path)
    if args.refresh:
        tokens.refresh()
        ttl = max(int(tokens.expires_at - time.time()), 0)
        print(f"Refreshed GOOGLE_OAUTH_ACCESS_TOKEN in {env_path} (valid for ~{ttl}s)")
        return 0

    session_state: dict[str, str | None] = {"session_id": None}
    for line in sys.stdin:
        stripped = line.strip()
        if not stripped:
            continue
        forward_request(stripped, tokens, session_state)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
