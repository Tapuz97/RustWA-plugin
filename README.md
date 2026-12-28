# RustWA plugin

Use this plugin to read WhatsApp conversations, draft replies and send authorized messages through a self-hosted [RustWA server and dashboard](https://github.com/Tapuz97/RustWA). You can connect multiple accounts and select one for each request.

## Set up the server

If someone already hosts RustWA for you, ask them for the login URL. If you host it yourself, follow the [server setup](https://github.com/Tapuz97/RustWA#quick-start), [link a WhatsApp account](https://github.com/Tapuz97/RustWA#link-a-whatsapp-account) and [configure plugin access](https://github.com/Tapuz97/RustWA#account-keys-and-the-rustwa-plugin). In the dashboard, open **Settings → Deployment → Plugin logins** to assign accounts and choose which can send messages.

## Choose a local client

Use one registration per client. Each manifest starts the same local Python 3.10+ bridge over stdio. Python must be available as `python3`. Use a trusted computer with a browser for account setup. No hosted bridge or credentials are included.

| Client | Manifest | Local setup |
| --- | --- | --- |
| [Codex and Agent Plugins](https://developers.openai.com/plugins/build/plugins) | `plugin.json` and `mcp.json` | Follow the Codex steps below. A compatibility manifest is in `.codex-plugin/`. |
| [Claude Code](https://code.claude.com/docs/en/plugins/manifest-reference) | `.claude-plugin/plugin.json` | Start Claude Code with `claude --plugin-dir /absolute/path/to/RustWA-plugin`. |
| [Cursor plug-in format](https://cursor.com/docs/plugins/building) | `.cursor-plugin/plugin.json` | Use a marketplace that reads the Cursor manifest and expands `${CURSOR_PLUGIN_ROOT}`. |
| [Gemini CLI](https://geminicli.com/docs/extensions/reference/) | `gemini-extension.json` | From the checkout, use `gemini extensions link .` for local development. |

If your client cannot expand the plugin path, register the stdio command `python3 /absolute/path/to/RustWA-plugin/client.py serve` directly. Direct MCP registration only exposes tools. Skill discovery and settings panels depend on the host. Ask for the `login` or `manage_accounts` tool when no settings panel is available.

Clients running as the same OS user share the existing RustWA account file. Only enable this plugin in clients you trust with those accounts. Tool results are visible to the calling assistant. Approve each recipient and exact message before sending. Disconnecting an account affects other clients using that file.

CI verifies the manifests and simulates their path substitutions for an isolated MCP handshake and tool listing. It does not install the host applications or sign in to a live account.

## Install in Codex

On the computer running Codex, install Git, the Codex CLI and Python 3.10 or later available as `python3`. Clone the plugin into a directory you plan to keep, since Codex uses it as the local marketplace source.

```sh
git clone https://github.com/Tapuz97/RustWA-plugin.git
cd RustWA-plugin
codex plugin marketplace add .
codex plugin add rustwa@rustwa-local
codex mcp get rustwa
```

Check that the last command reports `enabled: true` and a stdio command running `client.py serve`. For a cloud assistant using a connected computer, install the plugin on that computer and keep it online with access to the RustWA server.

## Sign in

Choose **Login** in **Plugin settings → RustWA** or ask Codex to sign in to RustWA. If the plugin already has a **Login URL**, it opens the server’s sign-in page directly. Otherwise, it opens the local account manager. Enter the URL supplied by your server owner and choose **Login**.

You can also open **Manage accounts** in plugin settings at any time to enter a different URL or manage existing connections.

Sign in on the server and approve the accounts you want to connect. One login can authorize several WhatsApp accounts. RustWA issues a separate credential for each account. Your password stays on the server's login page. Signing in again replaces the previous browser connection for the same account and server on this computer. Separate servers and manual keys stay available.

The URL must end in `/agent/login`. Include the deployment prefix when present. You can also set `RUSTWA_LOGIN_URL` or run one of these commands from the plugin directory to open the server login directly.

```sh
python3 client.py setup --login-url https://example.org/agent/login
python3 client.py setup --login-url https://example.org/rustwa/agent/login
```

## Verify the connection

Start a new task with RustWA selected and ask Codex to list your connected accounts and check the active account's status. The `list_accounts` tool returns the account ID, server, connection status and send permission. Check that `get_session` reports `connected` for the intended account. Both checks are read-only.

Use `list_chats` and `list_messages` to read conversations. Use `send_message` only when the account allows sending and you have authorized the recipient and text. Pass `account` and `server` to select a specific account, or include `connection_id` to distinguish a manual key from a browser login. Omitting the selectors uses the active account. A scoped call leaves the active account selected.

## Connect with an existing agent key

For older servers, open **Manage accounts** and choose **Connect with an existing agent key**, or run the manual setup command with the server's base URL.

```sh
python3 client.py setup --server https://example.org/rustwa
python3 client.py setup --server http://100.64.0.10:18095
```

Use HTTPS for DNS names. For a private Tailscale endpoint, use the server's Tailscale IPv4 address and the agent port. Both devices must be in the tailnet and allowed to connect. The server URL may include a base path such as `/rustwa`. The agent service must serve `/agent/api/v1/session` and `/agent/mcp`. The client appends these paths.

Paste manual keys into the local browser form only. The client checks the connection before saving it to `~/.rustwa/agent.json`. Windows protects this file with user-bound DPAPI. On Unix, the file is readable only by the current user. Never pass a key on the command line or paste it into chat.

## Local server mode

On a trusted RustWA server with the administrator API on `127.0.0.1:18093`, the local executor can use the current account key through loopback. This mode requires administrator access and stores only the session ID. Replace `demo` with the actual RustWA session ID.

```sh
python3 client.py setup --local-session demo
```

For a standalone MCP client instead of a plugin, register the same bridge directly from the plugin directory.

```sh
codex mcp add rustwa-agent -- python3 "$PWD/client.py" serve
```

## Disconnect

Open **Manage accounts** to switch the active account or disconnect a saved connection. Choose **Disconnect** on an account to revoke its browser-issued credential and forget it locally. Other accounts from the same login remain connected. For a manual key, disconnecting removes the local copy. Revoke the manual key in RustWA to cut off access on all devices that use it. Run `python3 client.py logout` to disconnect all accounts on this computer. The trusted local mode reads the current key on each request.

## Maintenance

The client uses the Python standard library. Dependabot checks the pinned GitHub Actions for updates daily and proposes changes by pull request.

[Check RustWA compatibility](https://github.com/Tapuz97/RustWA-plugin/actions/workflows/refresh.yml) runs daily at 04:37 UTC and can also be started manually on main. It runs the offline tests and checks public server source at a single RustWA revision for expected routes and tool names. It never starts RustWA, connects to WhatsApp or modifies a deployment. A failure calls for reviewing the server changes and the client together. Passing this check does not establish that response formats or a particular deployment are compatible.
