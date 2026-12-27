"""RustWA setup and stdio MCP bridge. Python 3.10+, standard library only."""
import argparse
import html
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import sys
import tempfile
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlsplit

LOCAL = "http://127.0.0.1:18093"
TAILNET = ipaddress.ip_network("100.64.0.0/10")
CONFIG = Path.home() / ".rustwa" / "agent.json"
MAX_RESPONSE = 16 * 1024 * 1024


class RustWAError(Exception):
    """Safe to display without leaking credentials or message contents."""


def origin(value):
    value = value.strip()
    if "://" not in value:
        value = "https://" + value
    url = urlsplit(value)
    if (
        not url.hostname or url.username is not None or url.password is not None
        or url.path not in ("", "/") or url.query or url.fragment
        or not re.fullmatch(r"[a-zA-Z0-9.\-:\[\]]+", url.netloc)
        or url.port == 0
    ):
        raise ValueError("Supply a server origin without a path, credentials or query.")
    if url.scheme == "http":
        try:
            address = ipaddress.ip_address(url.hostname)
        except ValueError:
            if url.hostname != "localhost":
                raise ValueError("Use HTTPS for server names.") from None
        else:
            if not address.is_loopback and address not in TAILNET:
                raise ValueError("HTTP requires loopback or a Tailscale IPv4 address.")
    elif url.scheme != "https":
        raise ValueError("Use HTTPS or private HTTP.")
    return f"{url.scheme}://{url.netloc}"


def key(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", value):
        raise RustWAError("Enter the 64-character key from RustWA Settings.")
    return value


def request(server, path, token=None, message=None, session=None, version=None):
    """Connect directly, with no proxies or redirects."""
    url = urlsplit(server)
    transport = http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection
    connection = transport(url.hostname, url.port, timeout=25)
    headers = {"Accept": "application/json, text/event-stream"}
    if token:
        headers["Authorization"] = "Bearer " + key(token)
    if session:
        headers["Mcp-Session-Id"] = session
    if version:
        headers["MCP-Protocol-Version"] = version
    body = None
    if message is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(message).encode()
    try:
        connection.request("POST" if body else "GET", path, body, headers)
        response = connection.getresponse()
        if response.status in (401, 403):
            raise RustWAError("Access denied. Check the server and sign in with an active key.")
        if response.status not in (200, 202):
            raise RustWAError(f"RustWA returned HTTP {response.status}. Check the server address.")
        raw = response.read(MAX_RESPONSE + 1)
        if len(raw) > MAX_RESPONSE:
            raise RustWAError("Response too large. Request fewer messages.")
        if not raw and response.status == 202:
            return None, None
        if response.getheader("Content-Type", "").split(";")[0] != "application/json":
            raise RustWAError("Expected a JSON response from RustWA.")
        result = json.loads(raw)
        if not isinstance(result, dict):
            raise RustWAError("Invalid RustWA response.")
        return result, response.getheader("Mcp-Session-Id")
    except (OSError, ValueError, http.client.HTTPException):
        raise RustWAError("Cannot reach RustWA. Check the address, network and TLS certificate.") from None
    finally:
        connection.close()


def check(server, token):
    result, _ = request(server, "/agent/api/v1/session", token)
    if not result or not all(isinstance(result.get(field), str) for field in ("id", "status")):
        raise RustWAError("RustWA did not return an account status.")
    return result


def local_key(account):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", account):
        raise RustWAError("Invalid local session ID.")
    result, _ = request(LOCAL, f"/api/v1/sessions/{account}/agent-key?reveal=true")
    if not result or not result.get("configured"):
        raise RustWAError("Generate a key for this account in RustWA Settings first.")
    return key(result.get("token"))


def windows_protect(data, decrypt=False):
    """Bind the saved configuration to the current Windows user using DPAPI."""
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.c_void_p)]

    source = ctypes.create_string_buffer(data)
    incoming = Blob(len(data), ctypes.addressof(source))
    outgoing = Blob()
    api = ctypes.windll.crypt32
    operation = api.CryptUnprotectData if decrypt else api.CryptProtectData
    if not operation(ctypes.byref(incoming), None, None, None, None, 1, ctypes.byref(outgoing)):
        raise RustWAError("Windows could not access this user's saved RustWA connection.")
    try:
        return ctypes.string_at(outgoing.data, outgoing.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(outgoing.data))


def save(config):
    CONFIG.parent.mkdir(mode=0o700, exist_ok=True)
    data = json.dumps(config).encode()
    if os.name == "nt":
        data = windows_protect(data)
    with tempfile.NamedTemporaryFile(dir=CONFIG.parent, delete=False) as file:
        temporary = Path(file.name)
        file.write(data)
    try:
        temporary.replace(CONFIG)
    finally:
        temporary.unlink(missing_ok=True)


def load():
    if not CONFIG.is_file():
        raise RustWAError("Run RustWA setup on this computer first.")
    if os.name != "nt" and CONFIG.stat().st_mode & 0o077:
        raise RustWAError("RustWA configuration must be private to this user.")
    data = CONFIG.read_bytes()
    if os.name == "nt":
        data = windows_protect(data, decrypt=True)
    config = json.loads(data)
    if not isinstance(config, dict):
        raise RustWAError("Invalid configuration. Run RustWA setup again.")
    return config


def login(server):
    """Accept the key only on an ephemeral, same-origin loopback form."""
    path = "/" + secrets.token_urlsafe(32)
    completed = False

    class SignIn(BaseHTTPRequestHandler):
        timeout = 10

        def log_message(self, *_):
            pass

        def page(self, error=""):
            message = "Connected. Close this window and reload RustWA." if completed else f"""
                <p>{html.escape(server)}</p>
                <form method="post">
                    <label for="key">Agent key</label>
                    <input id="key" type="password" name="key" required minlength="64"
                           maxlength="64" autocomplete="off" autofocus>
                    <button>Connect</button>
                </form>
                <p role="alert">{html.escape(error)}</p>
            """
            content = f"""<!doctype html><html lang="en"><meta charset="utf-8">
                <meta name="viewport" content="width=device-width,initial-scale=1">
                <title>Connect to RustWA</title>
                <style>
                    body {{ font: 16px system-ui; max-width: 26rem; margin: 12vh auto; padding: 1rem; }}
                    p {{ overflow-wrap: anywhere; }}
                    input, button {{ box-sizing: border-box; width: 100%; font: inherit;
                        padding: .7rem; margin: .6rem 0; border: 1px solid #aaa; border-radius: .45rem; }}
                    button {{ color: white; background: #b13520; border: 0; cursor: pointer; }}
                </style>
                <h1>Connect to RustWA</h1>{message}</html>""".encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(content)

        def allowed(self):
            return self.headers.get("Host") == host and self.path == path

        def do_GET(self):
            if self.allowed():
                self.page()
            else:
                self.send_error(404)

        def do_POST(self):
            nonlocal completed
            length = self.headers.get("Content-Length", "")
            if not length.isdecimal() or len(length) > 4 or int(length) > 1024:
                self.send_error(400)
                return
            body = self.rfile.read(int(length))
            if (not self.allowed() or self.headers.get("Origin") != f"http://{host}"
                    or self.headers.get_content_type() != "application/x-www-form-urlencoded"):
                self.send_error(403)
                return
            fields = parse_qs(body.decode("ascii", "replace"))
            try:
                token = key(fields.get("key", [""])[0].strip())
                check(server, token)
                save({"server": server, "key": token})
                completed = True
                self.page()
            except RustWAError as exc:
                self.page(str(exc))
            except OSError:
                self.page("Could not save the RustWA connection on this computer.")

    with HTTPServer(("127.0.0.1", 0), SignIn) as listener:
        listener.timeout = 1
        host = f"127.0.0.1:{listener.server_port}"
        url = f"http://{host}{path}"
        print(f"Open {url} on this computer to sign in.", flush=True)
        webbrowser.open(url)
        deadline = time.monotonic() + 300
        while not completed and time.monotonic() < deadline:
            listener.handle_request()
    if not completed:
        raise RustWAError("Sign-in timed out. Run setup again.")


class Bridge:
    def __init__(self, config):
        self.account = config.get("local_session")
        self.server = LOCAL if self.account else origin(config["server"])
        self.token = None if self.account else key(config["key"])
        self.session = self.version = self.initialize = None

    def exchange(self, message):
        reply, session = request(self.server, "/agent/mcp", self.token, message, self.session, self.version)
        if message.get("method") == "initialize" and reply and "result" in reply:
            self.initialize = message
            self.session = session
            self.version = reply["result"]["protocolVersion"]
        return reply

    def forward(self, message):
        if self.account:
            token = local_key(self.account)
            if self.token != token:
                self.token = token
                self.session = self.version = None
                if self.initialize and message.get("method") != "initialize":
                    self.exchange(self.initialize)
                    self.exchange({"jsonrpc": "2.0", "method": "notifications/initialized"})
        return self.exchange(message)


def serve(config):
    bridge = Bridge(config)
    for line in sys.stdin.buffer:
        try:
            message = json.loads(line)
            if not isinstance(message, dict):
                raise ValueError
        except ValueError:
            continue
        try:
            reply = bridge.forward(message)
        except RustWAError as exc:
            reply = {"jsonrpc": "2.0", "id": message.get("id"),
                     "error": {"code": -32000, "message": str(exc)}}
        if "id" in message and reply:
            print(json.dumps(reply), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    setup = commands.add_parser("setup")
    target = setup.add_mutually_exclusive_group(required=True)
    target.add_argument("--server", type=origin)
    target.add_argument("--local-session", help="Trust the RustWA administrator API on this computer only.")
    commands.add_parser("serve").add_argument("--local-session")
    commands.add_parser("logout")
    args = parser.parse_args()
    if args.command == "logout":
        CONFIG.unlink(missing_ok=True)
    elif args.command == "serve":
        serve({"local_session": args.local_session} if args.local_session else load())
    elif args.local_session:
        info = check(LOCAL, local_key(args.local_session))
        if info["id"] != args.local_session:
            raise RustWAError("The local key does not match the chosen account.")
        save({"local_session": args.local_session})
        print("Local RustWA account connected.")
    else:
        login(args.server)
        print("RustWA connected.")


if __name__ == "__main__":
    try:
        main()
    except RustWAError as exc:
        sys.exit(str(exc))
    except (OSError, ValueError, KeyError):
        sys.exit("Could not access the RustWA connection. Check setup and retry.")
