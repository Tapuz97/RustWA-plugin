# RustWA for Codex

The plugin connects a local Codex executor to a self-hosted RustWA server. It stores multiple connections and uses one active account at a time. It requires Python 3.10 or later available as `python3`.

## Sign in

In RustWA, select the account under **Settings → Accounts → Agent key**. Generate a read-only key or reveal an existing key. In the installed plugin choose **Manage accounts**, or ask Codex to open RustWA account settings. Sign in, switch accounts or disconnect in the local browser. For manual setup, run one of these commands from the plugin directory with your server's base URL.

```sh
python3 client.py setup --server https://example.org/rustwa
python3 client.py setup --server http://100.64.0.10:18095
```

Use HTTPS for DNS names. For a private Tailscale endpoint, use the server's Tailscale IPv4 address and the agent port. Both devices must be in the tailnet and allowed to connect. The server URL may include a base path such as /rustwa. The agent service must serve `/agent/api/v1/session` and `/agent/mcp`. The client appends these paths.

Paste the key into the local browser form. The client checks the connection before saving it to `~/.rustwa/agent.json`. Windows protects this file with user-bound DPAPI. On Unix, the file is readable only by the current user. Never pass a key on the command line or paste it into chat.

## Install

Run these commands in the plugin directory.

```sh
codex plugin marketplace add .
codex plugin add rustwa@rustwa-local
```

Start a new task with RustWA selected and ask it to check `get_session`. The plugin also exposes `list_chats` and `list_messages`. The account owner can enable sending in RustWA. Reload the task after changing permissions.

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

Run `python3 client.py logout` to remove the local configuration and stop active tasks. Revoke the key in RustWA to cut off access on all devices that use it. For a rotated key, repeat setup with the new key. The trusted local mode reads the current key on each request.
