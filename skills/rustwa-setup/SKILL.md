---
name: rustwa-setup
description: Connect this computer to a self-hosted RustWA server, change the server address, or replace a revoked agent key using the local sign-in page.
---

Use the selected computer's local plugin directory, two directories above this skill. Ask for the RustWA server origin if it is missing. Never ask for an agent key in chat. Confirm the intended server with the user before requesting a key.

Run `python3 client.py setup --server <origin>` from the plugin root, passing the origin as a single argument. The process opens a local browser form. Have the user paste their key from RustWA Settings → Accounts → Agent keys there. The terminal prints the local URL if the browser did not open. If the agent runs on a different machine, perform setup on that computer.

After success, reload the plugin or start a fresh task. Check `get_session` and report the account ID and connection state. For a revoked key, repeat sign-in with the replacement.
