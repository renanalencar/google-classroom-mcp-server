"""Unit tests for classroom_mcp_proxy."""

from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

from classroom_mcp_proxy import cli


class FakeHTTPResponse:
    """Minimal context-manager mock for urllib.request.urlopen."""

    def __init__(self, body: str, headers: dict[str, str] | None = None) -> None:
        self._body = body.encode("utf-8")
        self.headers = headers or {}

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> FakeHTTPResponse:
        return self

    def __exit__(self, *args: object) -> None:
        return None


class EnvAndAuthHelperTests(unittest.TestCase):
    def test_load_and_update_env_token(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_path = Path(tmp) / "nested" / ".env"
            cli.update_env_token(env_path, "GOOGLE_OAUTH_ACCESS_TOKEN", "tok-1")
            self.assertEqual(
                cli.load_env(env_path),
                {"GOOGLE_OAUTH_ACCESS_TOKEN": "tok-1"},
            )

            env_path.write_text(
                "# comment\nFOO=\"bar\"\nGOOGLE_OAUTH_ACCESS_TOKEN=old\n",
                encoding="utf-8",
            )
            cli.update_env_token(env_path, "GOOGLE_OAUTH_ACCESS_TOKEN", "new")
            loaded = cli.load_env(env_path)
            self.assertEqual(loaded["FOO"], "bar")
            self.assertEqual(loaded["GOOGLE_OAUTH_ACCESS_TOKEN"], "new")

    def test_extract_auth_code(self) -> None:
        url = "https://developers.google.com/oauthplayground?state=xyz&code=4/0Afr&scope=foo"
        self.assertEqual(cli.extract_auth_code(url), "4/0Afr")
        self.assertEqual(cli.extract_auth_code("  4/raw-code  "), "4/raw-code")

    def test_find_client_secret(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            secrets_dir = root / ".secrets"
            secrets_dir.mkdir()
            secret_file = secrets_dir / "client_secret_123.json"
            secret_file.write_text("{}", encoding="utf-8")
            self.assertEqual(cli.find_client_secret(None, search_root=root), secret_file)

            with self.assertRaises(FileNotFoundError):
                cli.find_client_secret(None, search_root=root / "missing")

    def test_resolve_env_path(self) -> None:
        with patch.dict(os.environ, {"CLASSROOM_MCP_ENV": "/tmp/custom.env"}, clear=False):
            self.assertEqual(cli.resolve_env_path(None), Path("/tmp/custom.env").resolve())
            self.assertEqual(cli.resolve_env_path("/tmp/cli.env"), Path("/tmp/cli.env").resolve())


class ProxyForwardingTests(unittest.TestCase):
    def test_forward_request_retries_on_401_and_persists_session(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_path = Path(tmp) / ".env"
            env_path.write_text(
                "\n".join(
                    [
                        "GOOGLE_OAUTH_CLIENT_ID=cid",
                        "GOOGLE_OAUTH_CLIENT_SECRET=csec",
                        "GOOGLE_OAUTH_REFRESH_TOKEN=rtok",
                        "GOOGLE_OAUTH_ACCESS_TOKEN=stale-tok",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            tokens = cli.TokenManager(env_path)
            tokens.expires_at = 9999999999.0  # force initial use of stale-tok

            calls: list[str] = []

            def fake_urlopen(req: object, timeout: int = 20) -> FakeHTTPResponse:
                url = req.full_url  # type: ignore[attr-defined]
                calls.append(url)
                if url == cli.TOKEN_URL:
                    return FakeHTTPResponse(
                        json.dumps({"access_token": "fresh-tok", "expires_in": 3600})
                    )
                auth = req.headers.get("Authorization")  # type: ignore[attr-defined]
                if auth == "Bearer stale-tok":
                    raise urllib.error.HTTPError(
                        url, 401, "Unauthorized", {}, io.BytesIO(b"expired")
                    )
                return FakeHTTPResponse(
                    json.dumps({"jsonrpc": "2.0", "id": 1, "result": {"ok": True}}),
                    headers={"Mcp-Session-Id": "sess-42", "Content-Type": "application/json"},
                )

            stdout_buf = io.StringIO()
            session_state: dict[str, str | None] = {"session_id": None}
            with (
                patch("urllib.request.urlopen", side_effect=fake_urlopen),
                patch("sys.stdout", stdout_buf),
            ):
                cli.forward_request(
                    json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}),
                    tokens,
                    session_state,
                )

            self.assertEqual(session_state["session_id"], "sess-42")
            self.assertEqual(cli.load_env(env_path)["GOOGLE_OAUTH_ACCESS_TOKEN"], "fresh-tok")
            self.assertEqual(
                json.loads(stdout_buf.getvalue().strip()),
                {"jsonrpc": "2.0", "id": 1, "result": {"ok": True}},
            )
            self.assertEqual(len(calls), 3)


if __name__ == "__main__":
    unittest.main()
