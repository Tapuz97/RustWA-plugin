---
name: rustwa-setup
description: Sign in to a self-hosted RustWA server, manage connected accounts or disconnect this computer.
---

When the user asks to sign in, call the RustWA `login` tool with no arguments. If a login URL is configured, it opens the server’s sign-in page directly. Ask the user to sign in and approve the accounts in their browser. Keep credentials out of chat and tool arguments.

If the URL is missing, `login` opens the local account manager. Ask the user to enter the server’s HTTPS login URL, including the deployment prefix and `/agent/login`, and choose **Login**.

In clients with RustWA plugin settings, the user can also open **Manage accounts** there. Call `manage_accounts` to enter a different login URL, switch or disconnect accounts, or use an existing agent key on an older server.

After the user completes sign-in, call `list_accounts` and report the connected accounts and their status. For a revoked connection, use `login` again.
