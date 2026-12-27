# RustWA for Codex

The plugin connects a local Codex executor to a self-hosted RustWA server. It stores multiple connections and uses one active account at a time. It requires Python 3.10 or later available as `python3`.

## Sign in

In the installed plugin choose **Manage accounts**, or ask Codex to open RustWA account settings. Enter the **Login URL** supplied by your server owner, choose **Login**, and approve the connection on the server's sign-in page. One login can authorize several WhatsApp accounts. RustWA issues a separate credential for each account. Your password stays on the server's login page.

The URL must end in `/agent/login`. Include the deployment prefix when present. Set `RUSTWA_LOGIN_URL` to prefill the form or run one of these commands from the plugin directory to open the server login directly.

```sh
python3 client.py setup --login-url https://example.org/agent/login
python3 client.py setup --login-url https://example.org/rustwa/agent/login
```

For older servers, choose **Connect with an existing agent key** or use the manual setup command with the server's base URL.

```sh
python3 client.py setup --server https://example.org/rustwa
python3 client.py setup --server http://100.64.0.10:18095
```

Use HTTPS for DNS names. For a private Tailscale endpoint, use the server's Tailscale IPv4 address and the agent port. Both devices must be in the tailnet and allowed to connect. The server URL may include a base path such as /rustwa. The agent service must serve `/agent/api/v1/session` and `/agent/mcp`. The client appends these paths.

Paste manual keys into the local browser form only. The client checks the connection before saving it to `~/.rustwa/agent.json`. Windows protects this file with user-bound DPAPI. On Unix, the file is readable only by the current user. Never pass a key on the command line or paste it into chat.

## Install

Run these commands in the plugin directory.

```sh
codex plugin marketplace add .
codex plugin add rustwa@rustwa-local
```

Start a new task with RustWA selected and ask it to call `list_accounts`. The result contains each connection's account ID, server, status and sending permission. Use `get_session`, `list_chats`, `list_messages` and, when permitted, `send_message` with an optional `account` and `server`. For duplicate connections include the `connection_id`. With no selector the tool uses the active account. A scoped call leaves the active account selected.

For a cloud assistant using a connected computer, install the plugin on the computer executing the task. The assistant needs that computer online and able to reach the RustWA origin.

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

Choose **Disconnect** on an account to revoke its browser-issued credential and forget it locally. Other accounts from the same login remain connected. For a manual key, disconnecting removes the local copy. Revoke the manual key in RustWA to cut off access on all devices that use it. Run `python3 client.py logout` to disconnect all accounts on this computer. The trusted local mode reads the current key on each request.
