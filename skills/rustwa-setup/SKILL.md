---
name: rustwa-setup
description: Connect this computer to a self-hosted RustWA server, change the server address, or replace a revoked agent key using the local sign-in page.
---

Call the RustWA `manage_accounts` tool on the computer running this plugin. It opens the local account page. The user can connect, select or disconnect an account there. Keep keys out of chat and tool arguments.

For sign-in, use the server address and key from RustWA Settings → Accounts → Agent key. Use the HTTPS base URL, including any deployment path, for access outside the tailnet. Enter the key only in the local form.

After sign-in, start a fresh task if the tools are missing. Check `get_session` and report the account ID and connection state. For a revoked key, repeat sign-in with the replacement.
