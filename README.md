# classroom-mcp-proxy

A zero-dependency Python `stdio`-to-HTTP MCP proxy for the [Google Classroom MCP server](https://classroommcp.googleapis.com/mcp/v1) with automatic OAuth 2.0 token generation and refresh.

## Features

- **Zero external dependencies**: Uses only the Python standard library (`>=3.10`).
- **Stdio-to-HTTP bridge**: Works with any MCP client that supports `stdio` servers (Claude Code, Codex CLI, Pi Agent, OpenCode, etc.).
- **Automatic token refresh**: Refreshes `GOOGLE_OAUTH_ACCESS_TOKEN` on startup, before expiry, and automatically retries on `HTTP 401`.
- **Automated OAuth login (`--login`)**: Generates `GOOGLE_OAUTH_REFRESH_TOKEN` and `GOOGLE_OAUTH_ACCESS_TOKEN` directly from your Google `client_secret_*.json` (supports both local loopback capture for Desktop/`installed` clients and redirect-URL paste for Web clients).

## 1. Install

```bash
# With pipx (recommended for global CLI usage)
pipx install .

# Or with uv
uv tool install .

# Or editable install in a virtualenv
pip install -e .
```

You can also run it directly from a git URL without cloning:

```bash
uvx --from "git+https://github.com/<org>/<repo>.git#subdirectory=classroom-mcp-proxy" classroom-mcp-proxy --help
```

## 2. Generate OAuth Tokens

1. Download your OAuth 2.0 `client_secret_*.json` from Google Cloud Console (enable Google Classroom API / Classroom MCP in your project).
2. Run `--login` to authorize and save credentials to `.env`:

```bash
classroom-mcp-proxy --login --client-secret /path/to/client_secret_xxx.json --env ~/.config/classroom-mcp-proxy/.env
```

To manually refresh your access token later:

```bash
classroom-mcp-proxy --refresh --env ~/.config/classroom-mcp-proxy/.env
```

> Never commit `.env` or `client_secret_*.json`. Both are ignored by `.gitignore`.

## 3. Configure Your AI CLI

All examples below use `~/.config/classroom-mcp-proxy/.env` via `CLASSROOM_MCP_ENV` so the proxy works from any directory.

### Claude Code

```bash
claude mcp add --scope user --transport stdio classroom \
  -e CLASSROOM_MCP_ENV="$HOME/.config/classroom-mcp-proxy/.env" \
  -- classroom-mcp-proxy
```

Or in `.mcp.json`:

```json
{
  "mcpServers": {
    "classroom": {
      "command": "classroom-mcp-proxy",
      "env": {
        "CLASSROOM_MCP_ENV": "/home/YOUR_USER/.config/classroom-mcp-proxy/.env"
      }
    }
  }
}
```

### Codex CLI (`~/.codex/config.toml`)

```toml
[mcp_servers.classroom]
command = "classroom-mcp-proxy"

[mcp_servers.classroom.env]
CLASSROOM_MCP_ENV = "/home/YOUR_USER/.config/classroom-mcp-proxy/.env"
```

### Pi Agent (`~/.pi/agent/mcp.json`)

```json
{
  "mcpServers": {
    "classroom": {
      "command": "classroom-mcp-proxy",
      "env": {
        "CLASSROOM_MCP_ENV": "/home/YOUR_USER/.config/classroom-mcp-proxy/.env"
      }
    }
  }
}
```

### OpenCode (`~/.config/opencode/opencode.json`)

```json
{
  "$schema": "https://opencode.ai/config.json",
  "mcp": {
    "classroom": {
      "type": "local",
      "command": ["classroom-mcp-proxy"],
      "environment": {
        "CLASSROOM_MCP_ENV": "/home/YOUR_USER/.config/classroom-mcp-proxy/.env"
      },
      "enabled": true
    }
  }
}
```

## Development

```bash
python3 -m unittest discover -s tests
```
