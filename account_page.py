"""Private, short-lived account management page for the local RustWA plugin."""
import base64
import json
import re
import secrets
import threading
import time
import webbrowser
from html import escape
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit


STYLE = """
:root {
    color-scheme: light dark;
    --bg: #f7f7f8;
    --text: #202124;
    --muted: #61646a;
    --line: #dedfe2;
    --surface: #fff;
    --accent: #b53821;
    --focus: #d75435;
    --success: #176848;
}
@media (prefers-color-scheme: dark) {
    :root {
        --bg: #191919;
        --text: #f3f3f4;
        --muted: #b2b3b7;
        --line: #404042;
        --surface: #232324;
        --accent: #ff937e;
        --focus: #ff937e;
        --success: #91dcad;
    }
}
* { box-sizing: border-box; }
body {
    background: var(--bg); color: var(--text); font: 15px/1.5 system-ui, sans-serif;
    margin: 0 auto; max-width: 42rem; padding: clamp(1rem, 5vw, 3rem) 1.1rem;
}
header, article, .buttons { display: flex; align-items: center; gap: .8rem; }
header { justify-content: space-between; padding-bottom: 1.5rem; border-bottom: 1px solid var(--line); }
header > div { display: flex; align-items: center; gap: .75rem; }
h1, h2, p { margin: 0; }
h1 { font-size: 1.45rem; letter-spacing: -.04em; }
h2 { font-size: 1.08rem; margin: 1.5rem 0 .5rem; }
article { padding: 1rem 0; border-bottom: 1px solid var(--line); flex-wrap: wrap; }
article > div:first-child { flex: 1 1 14rem; min-width: 0; overflow-wrap: anywhere; }
small, p { color: var(--muted); font-size: .9rem; }
strong { display: block; }
.active, [role=status] { color: var(--success); }
[role=alert], .disconnect { color: var(--accent); }
[role=alert], [role=status] { margin: 1rem 0; }
button, input {
    font: inherit; color: inherit; border: 1px solid var(--line);
    padding: .55rem .9rem; border-radius: .6rem; background: var(--surface);
}
button { cursor: pointer; font-weight: 550; font-size: .9rem; }
button:hover { border-color: var(--muted); }
:focus-visible { outline: 2px solid var(--focus); outline-offset: 2px; }
label { display: block; font-weight: 550; font-size: .9rem; margin: 1rem 0 .35rem; }
input { width: 100%; }
details { margin-top: 1.5rem; }
summary { cursor: pointer; color: var(--muted); }
.connect { margin-top: 1.25rem; color: white; background: #b53821; border-color: #b53821; }
.connect:hover { background: #9e2f1b; }
@media (max-width: 460px) {
    .buttons { flex-wrap: wrap; }
    .connect { width: 100%; }
    input { font-size: 16px; }
}
"""


def _identity(account):
    identity = [account["server"], account["id"]]
    if account.get("connection_id"):
        identity.append(account["connection_id"])
    return json.dumps(identity)


def _account_slot(account):
    # A browser login rotates the credential ID, not the account it authorizes.
    server = urlsplit(account["server"])
    return (server.scheme, server.netloc.lower(), server.path.rstrip("/"),
            account["id"], bool(account.get("connection_id")))


def save_connections(load, save, revoke, entries):
    """Replace only the granted accounts and retire their old browser keys after saving."""
    config = load()
    accounts = config["accounts"]
    active = accounts[config["active"]] if config["active"] is not None else None
    replacements = {_account_slot(entry): entry for entry in entries}
    updated = []
    retired = []
    for account in accounts:
        slot = _account_slot(account)
        replacement = replacements.get(slot)
        if replacement is None:
            updated.append(account)
            continue
        if replacement not in updated:
            updated.append(replacement)
        if account is active:
            active = replacement
        if account.get("connection_id") and account["connection_id"] != replacement["connection_id"]:
            retired.append(account)
    updated.extend(entry for entry in entries if entry not in updated)
    if active is None or not entries[0].get("connection_id"):
        active = entries[0]
    config["accounts"] = updated
    config["active"] = updated.index(active)
    if entries[0].get("connection_id"):
        config["login_url"] = entries[0]["server"] + "/agent/login"
    save(config)

    cleaned = True
    for account in retired:
        try:
            revoke(account)
        except Exception:
            # A cleanup failure must never roll back an already saved sign-in.
            cleaned = False
    return cleaned


def _account_row(account, active):
    name = escape(account.get("display_name") or account["id"])
    if name != escape(account["id"]):
        name += f" ({escape(account['id'])})"
    server = escape(account["server"])
    connection = account.get("connection_id")
    label = f" · {escape(connection[:8])}" if connection else " · Manual key"
    action = ('<span class="active">Active</span>' if active else
              '<button name="action" value="activate">Use account</button>')
    return f"""
        <article>
            <div><strong>{name}</strong><small>{server}{label}</small></div>
            <form class="buttons" method="post">
                <input type="hidden" name="account" value="{escape(_identity(account))}">
                {action}
                <button name="action" value="disconnect" class="disconnect">Disconnect</button>
            </form>
        </article>"""


def _page(config, server, login_url, status, error, closed):
    logo = base64.b64encode(Path(__file__).with_name("assets").joinpath("rustwa-mark.svg").read_bytes()).decode()
    rows = "".join(_account_row(account, i == config["active"])
                   for i, account in enumerate(config["accounts"]))
    heading = "Connect another account" if rows else "Connect an account"
    alert = f'<p role="alert">{escape(error)}</p>' if error else ""
    notice = f'<p role="status">{escape(status)}</p>' if status else ""
    content = f"""
        <header>
            <div><img width="40" height="40" alt="" src="data:image/svg+xml;base64,{logo}">
                <h1>RustWA</h1></div>
            <form method="post"><button name="action" value="close">Close</button></form>
        </header>
        {alert}{notice}
        <h2>Connected accounts</h2>
        {rows or '<p>No accounts connected on this computer.</p>'}
        <h2>{heading}</h2>
        <p>Sign in on your RustWA server and approve this computer.</p>
        <form method="post" autocomplete="off">
            <label for="login-url">Login URL</label>
            <input id="login-url" name="login_url" value="{escape(login_url)}"
                   placeholder="https://rustwa.example.org/agent/login"
                   spellcheck="false" autocapitalize="none" maxlength="512" required>
            <button class="connect" name="action" value="login">Login</button>
        </form>
        <details {'open' if server else ''}>
        <summary>Connect with an existing agent key</summary>
        <form method="post" autocomplete="off">
            <label for="server">Server address</label>
            <input id="server" name="server" value="{escape(server)}" placeholder="https://rustwa.example.org"
                   spellcheck="false" autocapitalize="none" maxlength="512" required>
            <label for="key">Agent key</label>
            <input id="key" name="key" type="password" placeholder="64-character key"
                   minlength="64" maxlength="64" autocomplete="off" required>
            <button class="connect" name="action" value="connect">Connect</button>
        </form></details>"""
    if closed:
        content = "<h1>RustWA</h1><p>Account management has ended. Close this window.</p>"
    return f"""<!doctype html>
        <html lang="en"><head><meta charset="utf-8">
        <meta name="viewport" content="width=device-width,initial-scale=1">
        <title>RustWA accounts</title><style>{STYLE}</style></head>
        <body><main>{content}</main></body></html>""".encode()


def open_accounts(load, save, check, origin, key, initial_server="", *,
                  initial_login="", begin_login=None, revoke=None, completion=None, direct=False):
    """Open the local sign-in form without blocking MCP requests."""
    if initial_server:
        initial_server = origin(initial_server)
    path = "/" + secrets.token_urlsafe(32)
    closed = threading.Event()
    deadline = time.monotonic() + 300

    pending = None
    notice = ""

    def connect(entries):
        cleaned = save_connections(load, save, revoke, entries)
        if completion:
            completion.set()
        return cleaned

    class Accounts(BaseHTTPRequestHandler):
        timeout = 8

        def log_message(self, *_):
            pass

        def allowed(self):
            return (self.path == path and self.headers.get_all("Host") == [host]
                    and time.monotonic() < deadline)

        def page(self, status="", error=""):
            try:
                config = load()
                content = _page(config, initial_server, initial_login, status, error, closed.is_set())
            except Exception:
                self.send_error(500, "Could not open local RustWA accounts.")
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-store")
            # Chrome sends Origin: null on form submissions with no-referrer.
            self.send_header("Referrer-Policy", "same-origin")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'none'; img-src data:; "
                             "style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
            self.end_headers()
            self.wfile.write(content)

        def do_GET(self):
            if urlsplit(self.path).path == "/callback":
                self.callback()
                return
            if not self.allowed():
                self.send_error(404)
                return
            self.page(status=notice)

        def callback(self):
            nonlocal pending, notice
            if (self.headers.get_all("Host") != [host] or not pending
                    or time.monotonic() >= deadline or len(self.path) > 2048):
                self.send_error(403)
                return
            try:
                fields = parse_qs(urlsplit(self.path).query, strict_parsing=True, max_num_fields=2)
                state, = fields["state"]
                if not state.isascii() or not secrets.compare_digest(state, pending.state):
                    raise ValueError
                if fields.keys() == {"error", "state"} and fields["error"] == ["access_denied"]:
                    pending = None
                    self.page(error="Sign-in was cancelled.")
                    return
                code, = fields["code"]
                if not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", code):
                    raise ValueError
            except (ValueError, KeyError):
                self.send_error(403)
                return
            attempt, pending = pending, None
            try:
                entries = attempt.exchange(code)
                try:
                    cleaned = connect(entries)
                except Exception:
                    for account in entries:
                        revoke(account)
                    raise
            except Exception:
                self.page(error="Sign-in failed. Start a new login in RustWA.")
                return
            count = len(entries)
            status = "Account connected." if count == 1 else f"{count} accounts connected."
            # A refresh should display the result without replaying the one-use callback.
            notice = status + " You can return to Codex."
            if not cleaned:
                notice += " An older key could not be revoked. Check Agent keys on the RustWA server."
            self.send_response(303)
            self.send_header("Location", path)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_POST(self):
            nonlocal pending, initial_login, notice
            if (not self.allowed() or self.headers.get_all("Origin") != [f"http://{host}"]
                    or self.headers.get_content_type() != "application/x-www-form-urlencoded"
                    or self.headers.get("Transfer-Encoding")):
                self.send_error(403)
                return
            if len(self.headers.get_all("Content-Length", [])) != 1:
                self.send_error(400)
                return
            length = self.headers.get("Content-Length", "")
            if not length.isdecimal() or len(length) > 4 or int(length) > 4096:
                self.send_error(400)
                return
            try:
                body = self.rfile.read(int(length))
                fields = parse_qs(body.decode("ascii"), strict_parsing=True, max_num_fields=3)
                if any(len(items) != 1 for items in fields.values()):
                    raise ValueError
                action = fields["action"][0]
                notice = ""
                if action == "close":
                    closed.set()
                    self.page()
                    return
                if action == "login":
                    pending = begin_login(fields["login_url"][0], callback_url)
                    initial_login = pending.url
                    threading.Thread(target=webbrowser.open, args=(pending.authorize,), daemon=True).start()
                    self.page(status="Complete sign-in in the new browser tab.")
                    return
                config = load()
                accounts = config["accounts"]
                if action == "connect":
                    server = origin(fields["server"][0].strip())
                    token = key(fields["key"][0].strip())
                    info = check(server, token)
                    connect([{"server": server, "key": token, "id": info["id"]}])
                    self.page(status="Account connected.")
                    return
                if action in ("activate", "disconnect"):
                    index = next((i for i, account in enumerate(accounts)
                                  if _identity(account) == fields["account"][0]), None)
                    if index is None:
                        self.page(error="The account list changed. Select an account again.")
                        return
                    if action == "activate":
                        config["active"] = index
                        status = "Active account changed."
                    else:
                        if revoke:
                            revoke(accounts[index])
                        accounts.pop(index)
                        if config["active"] == index:
                            config["active"] = None
                        elif config["active"] is not None and config["active"] > index:
                            config["active"] -= 1
                        status = "Account disconnected from this computer."
                else:
                    raise ValueError
                save(config)
            except (ValueError, KeyError, IndexError):
                self.page(error="Check the login URL or manual connection details and try again.")
                return
            except Exception:
                self.page(error="Could not update the connection. Check the server and try again.")
                return
            self.page(status=status)

    listener = HTTPServer(("127.0.0.1", 0), Accounts)
    listener.timeout = 0.5
    host = f"127.0.0.1:{listener.server_port}"
    url = f"http://{host}{path}"
    callback_url = f"http://{host}/callback"
    if direct:
        pending = begin_login(initial_login, callback_url)

    def serve():
        with listener:
            while not closed.is_set() and time.monotonic() < deadline:
                listener.handle_request()

    threading.Thread(target=serve, daemon=True).start()
    destination = pending.authorize if direct else url
    threading.Thread(target=webbrowser.open, args=(destination,), daemon=True).start()
    return url
