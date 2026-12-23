# AGENTS.md

The operating contract and setup guide for OpenCode and other agents working in `classroom-mcp-proxy`.

## Core Identity & Architecture
- **Single File System:** The core logic lives in `src/classroom_mcp_proxy/cli.py`. Do not create new source modules.
- **Stdlib Only:** This proxy runs on Python >=3.10 standard library only. Do not add external dependencies (`requests`, `oauthlib`, etc.) to `pyproject.toml` or code.

### Request Path & Token Lifecycle
- `main` → `forward_request(raw_line, tokens, session_state)` → `TokenManager.get_token()` → `urllib` POST with `Bearer` auth.
- **Session ID:** The `Mcp-Session-Id` response header is saved in `session_state` and sent on later requests.
- **Responses:** Emitted as one JSON line each. For `text/event-stream` (SSE), each `data:` line is emitted as its own stdout line.
- **Errors:** A request with an `id` gets a JSON-RPC `-32000` error on stdout. Notifications (no `id`) only log to stderr (stdout must carry only valid responses).
- **HTTP 401:** Retried once with `force_refresh=True`.
- **Token Refresh:** Config is read from `os.environ` first, then the `.env` file. `refresh()` rewrites the new `GOOGLE_OAUTH_ACCESS_TOKEN` into the `.env` file line by line, preserving other entries.

## Run & Test Commands
Always use `PYTHONPATH=src` before testing so the uninstalled package is correctly discovered:
- Run all tests: `PYTHONPATH=src python3 -m unittest discover -s tests`
- Run single test: `PYTHONPATH=src python3 -m unittest tests.test_proxy.ProxyForwardingTests.<test_name>`
- Manual run: `classroom-mcp-proxy --env PATH --refresh` (ensure you installed the app via `pip install -e .` first)

## Development Workflow
- **Dependencies:** None. Ignore any instructions or impulses to install linting or formatting tools, as none are configured for this repo. There are `# noqa` and `# type: ignore` comments in place; preserve them.
- **Mocking:** When writing or fixing tests that perform HTTP requests, mock `urllib.request.urlopen` using the `FakeHTTPResponse` utility provided in the test suite. Do not change the patch target.
- **Artifacts:** `build/` and `src/*.egg-info/` directories contain stale build artifacts. Ignore them and apply changes only inside `src/`.

## Token & Environment Rules
- **Resolution (`.env`):** `--env` flag → `CLASSROOM_MCP_ENV` → `./.env`. `CLASSROOM_MCP_ENV` is used since MCP clients start the proxy from arbitrary working directories.
- **Credentials:** `.env` and `client_secret_*.json` contain live credentials. Do NOT read, print, or commit them. They are in `.gitignore`.
