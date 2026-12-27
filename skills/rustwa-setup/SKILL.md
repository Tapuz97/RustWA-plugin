---
name: rustwa-setup
description: Sign in to a self-hosted RustWA server, switch accounts or disconnect this computer using the local account manager.
---

Call the RustWA `manage_accounts` tool on the computer running this plugin. It opens the local account page. The user can connect, select or disconnect an account there. Keep keys out of chat and tool arguments.

Choose Login with the HTTPS login URL supplied by the server owner, including the deployment prefix and /agent/login. Complete the sign-in and approve the authorized accounts in the browser. For older servers, use the secondary key form. Keep credentials out of chat.

After sign-in, start a fresh task if the tools are missing. Check `list_accounts` and report the connected accounts and their status. For a revoked connection, sign in again.
