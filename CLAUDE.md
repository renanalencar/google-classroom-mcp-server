# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

Stdlib-only Python package (`>=3.10`), single module `src/classroom_mcp_proxy/cli.py`.

```bash
# Run the test suite (the README's `python3 -m unittest discover -s tests` fails
# unless the package is installed, so put src/ on the path)
PYTHONPATH=src python3 -m unittest discover -s tests

# Run one test
PYTHONPATH=src python3 -m unittest tests.test_proxy.ProxyForwardingTests.test_forward_request_retries_on_401_and_persists_session

# Editable install (gives the `classroom-mcp-proxy` entry point)
pip install -e .

# Manual smoke tests of the CLI modes
classroom-mcp-proxy --env PATH --refresh
classroom-mcp-proxy --env PATH --login --client-secret PATH/client_secret_*.json
```

No linter, formatter, or type-checker is configured in the repo, although the code carries `# noqa` and `# type: ignore` comments.

## Architecture

The whole program is `cli.py`. It runs in one of three modes, selected in `main()`:

- **Proxy (default):** reads one JSON-RPC message per line from stdin and POSTs each to the Classroom MCP HTTP endpoint (`CLASSROOM_MCP_URL`). Responses are written to stdout as one JSON line each.
- **`--refresh`:** forces a token refresh and exits.
- **`--login`:** runs the OAuth authorization-code flow with PKCE and writes the tokens to `.env`.

### Request path

`main` → `forward_request(raw_line, tokens, session_state)` → `TokenManager.get_token()` → `urllib` POST with `Bearer` auth.

- **Session:** the `Mcp-Session-Id` response header is saved in `session_state` and sent on later requests.
- **Responses:** either plain JSON, or `text/event-stream`. For SSE, each `data:` line is emitted as its own stdout line.
- **Errors:** a request with an `id` gets a JSON-RPC `-32000` error on stdout. Notifications (no `id`) only log to stderr, because stdout must carry only valid responses.
- **401:** the loop retries once with `force_refresh=True`. Any other HTTP error is returned to the client.

### Token lifecycle (`TokenManager`)

- Config comes from `os.environ` first, then the `.env` file. The file is parsed once in `__init__`, and `refresh()` re-reads it.
- `expires_at` is set to `expires_in - 60` seconds. `expires_at = 0` at startup, so a process with a refresh token refreshes before its first request.
- `refresh()` writes the new `GOOGLE_OAUTH_ACCESS_TOKEN` back into the `.env` file in place.

### `.env` resolution

`resolve_env_path`: `--env` flag → `CLASSROOM_MCP_ENV` → `./.env`. MCP clients start the proxy from arbitrary working directories, so the README configures `CLASSROOM_MCP_ENV` explicitly.

### Login flow

`find_client_secret` → PKCE `code_challenge` (S256) → authorization URL with the `CLASSROOM_SCOPES` list. Desktop (`installed`) clients and localhost redirect URIs use a one-shot loopback HTTP server (`start_loopback_server`). Web clients without a localhost redirect fall back to pasting the redirected URL (`extract_auth_code`). Tokens are saved with `update_env_token`, which rewrites the file line by line and preserves other entries.

## Testing notes

- Tests mock HTTP by patching `urllib.request.urlopen` with `FakeHTTPResponse`. Keep the patch target as `urllib.request.urlopen` (the module-level attribute), not an import alias.
- Files under `build/` and `src/*.egg-info/` are stale, gitignored build artifacts. Edit `src/` only.
- `.env` and `client_secret_*.json` hold live credentials. Don't read or print them, and don't commit them.
