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
uvx --from "git+https://github.com/renanalencar/google-classroom-mcp-server.git" classroom-mcp-proxy --help
```

## 2. Enable Google Classroom MCP for Google Workspace

Before generating tokens, enable the service in Google Cloud and (if your organization restricts OAuth apps) allow it in the Google Workspace Admin Console:

### Step A — Enable the APIs in Google Cloud
1. Open [Google Cloud Console](https://console.cloud.google.com/) and select or create a project.
2. Enable both the Classroom API and the Classroom MCP service:
   ```bash
   gcloud services enable classroom.googleapis.com classroommcp.googleapis.com --project=YOUR_PROJECT_ID
   ```
   *(If `classroommcp.googleapis.com` is not yet visible, ensure your project/account is enrolled in the Google Workspace Developer Preview Program.)*

### Step B — Configure OAuth Consent Screen & Create `client_secret_*.json`
1. In Google Cloud Console, go to **APIs & Services → OAuth consent screen** (or **Google Auth Platform → Branding / Audience**).
2. Set User Type:
   - **Internal** (recommended for a single Google Workspace domain — no app verification required).
   - **External** (if sharing across different domains; add teammates under **Test users** while in Testing mode).
3. Go to **APIs & Services → Credentials → Create Credentials → OAuth client ID**:
   - Choose **Desktop app** (recommended — works automatically with `--login` local loopback capture), **or** **Web application** with `https://developers.google.com/oauthplayground` (or `http://127.0.0.1`) under **Authorized redirect URIs**.
4. Download the JSON file (`client_secret_*.json`).

### Step C — Allow Access in Google Workspace Admin Console (Workspace Admins)
If your Google Workspace organization restricts third-party OAuth or Classroom API access:
1. Sign in to [Google Admin Console](https://admin.google.com) with an administrator account.
2. **Allow Classroom API data access**:
   - Go to **Apps → Google Workspace → Classroom** (or **Apps → Additional Google services → Classroom**) → **Data access**.
   - Ensure users are allowed to grant OAuth access to Classroom data.
3. **Trust your OAuth Client ID**:
   - Go to **Security → Access and data control → API controls → Manage Third-Party App Access**.
   - Click **Add app → OAuth App Name or Client ID**, paste your `client_id` from `client_secret_*.json`, and mark it **Trusted** for the target Organizational Unit.

## 3. Set Up the `.env` File

The proxy reads its OAuth credentials from a `.env` file. You only need to create the location; `--login` (next section) fills in the values.

```bash
mkdir -p ~/.config/classroom-mcp-proxy
touch ~/.config/classroom-mcp-proxy/.env
chmod 600 ~/.config/classroom-mcp-proxy/.env
```

### Variables

| Variable | Required | Description |
|---|---|---|
| `GOOGLE_OAUTH_CLIENT_ID` | For refresh | OAuth client ID. Written by `--login`. |
| `GOOGLE_OAUTH_CLIENT_SECRET` | For refresh | OAuth client secret. Written by `--login`. |
| `GOOGLE_OAUTH_REFRESH_TOKEN` | For refresh | Long-lived token used to get new access tokens. Written by `--login`. |
| `GOOGLE_OAUTH_ACCESS_TOKEN` | Without a refresh token | Short-lived token (about 1 hour). Written by `--login` and updated on each refresh. |
| `CLASSROOM_MCP_URL` | No | MCP endpoint. Defaults to `https://classroommcp.googleapis.com/mcp/v1`. |

[`.env.example`](.env.example) also lists `GOOGLE_CLOUD_PROJECT_ID`, `GOOGLE_CLOUD_PROJECT_NUMBER` and `GOOGLE_WORKSPACE_USER`. The proxy does not read them.

### Manual setup

If you already have OAuth credentials, skip `--login` and add them yourself:

```dotenv
GOOGLE_OAUTH_CLIENT_ID=your-client-id.apps.googleusercontent.com
GOOGLE_OAUTH_CLIENT_SECRET=your-client-secret
GOOGLE_OAUTH_REFRESH_TOKEN=your-refresh-token
```

Use one `KEY=VALUE` per line. Lines starting with `#` are ignored. Do not use `export`, inline comments or variables such as `$HOME`, because they are not interpreted.

### Which file is used

The proxy picks the first of these:

1. The `--env PATH` flag
2. The `CLASSROOM_MCP_ENV` environment variable
3. `.env` in the current directory

A variable set in the process environment overrides the same key in the file. After a refresh, the proxy uses the new access token.

## 4. Generate OAuth Tokens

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

## 5. Configure Your AI CLI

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
