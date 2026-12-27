"""RustWA setup and stdio MCP bridge. Python 3.10+, standard library only."""
import argparse
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time
from urllib.parse import urlsplit
from account_page import open_accounts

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
        or not re.fullmatch(r"(?:/[a-zA-Z0-9_-]+)*/?", url.path)
        or url.query or url.fragment
        or not re.fullmatch(r"[a-zA-Z0-9.\-:\[\]]+", url.netloc)
        or url.port == 0
    ):
        raise ValueError("Enter a server URL with an optional base path and no credentials or query.")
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
    return f"{url.scheme}://{url.netloc}{url.path.rstrip('/')}"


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
        connection.request("POST" if body else "GET", url.path.rstrip("/") + path, body, headers)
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


def accounts():
    if not CONFIG.exists():
        return {"accounts": [], "active": None}
    config = load()
    if "accounts" in config:
        return config
    if "local_session" in config:
        return {"accounts": [], "active": None}
    # Convert the original single-account configuration when the user next saves.
    server = origin(config["server"])
    token = key(config["key"])
    try:
        account = check(server, token)["id"]
    except RustWAError:
        account = "Reconnect"
    return {"accounts": [{"server": server, "key": token, "id": account}], "active": 0}


def active_connection():
    if not CONFIG.exists():
        return None
    config = load()
    if "accounts" not in config:
        return config
    active = config["active"]
    if active is None:
        return None
    return config["accounts"][active]


def manage_accounts():
    return open_accounts(accounts, save, check, origin, key)


def login(server):
    before = CONFIG.stat().st_mtime_ns if CONFIG.exists() else None
    url = open_accounts(accounts, save, check, origin, key, initial_server=server)
    print(f"Open {url} on this computer to sign in.", flush=True)
    deadline = time.monotonic() + 300
    while time.monotonic() < deadline:
        if CONFIG.exists() and CONFIG.stat().st_mtime_ns != before:
            return
        time.sleep(0.5)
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


EMPTY = {"type": "object", "additionalProperties": False}
SETTINGS = {"readTool": "settings.read", "updateTool": "settings.update"}
LOCAL_TOOLS = [
    {
        "name": "manage_accounts",
        "title": "Manage accounts",
        "description": "Open the private RustWA sign-in page on this computer to connect, switch or disconnect an account. Enter keys only on that page.",
        "inputSchema": EMPTY,
        "annotations": {"readOnlyHint": False, "destructiveHint": False},
    },
    {
        "name": "settings.read",
        "title": "RustWA settings",
        "inputSchema": EMPTY,
        "annotations": {"readOnlyHint": True},
        "outputSchema": {
            "type": "object",
            "properties": {
                "schema": {"type": "object"},
                "values": {"type": "object"},
                "layout": {"type": "array", "items": {"type": "object"}},
            },
            "required": ["schema", "values"],
        },
    },
    {
        "name": "settings.update",
        "title": "Update RustWA settings",
        "inputSchema": {"type": "object", "properties": {"set": EMPTY}, "required": ["set"], "additionalProperties": False},
        "outputSchema": {"type": "object", "properties": {"values": EMPTY}, "required": ["values"]},
    },
]


def local_action(name, arguments):
    if name == "settings.update" and arguments == {"set": {}}:
        return {"content": [], "structuredContent": {"values": {}}}
    if arguments:
        raise RustWAError("Use the local account page to change your connection.")
    if name == "settings.read":
        return {"content": [], "structuredContent": {
            "schema": {"type": "object", "properties": {}},
            "values": {},
            "layout": [{
                "kind": "group",
                "title": "RustWA accounts",
                "items": [{"kind": "tool", "tool": "manage_accounts",
                           "description": "Connect a server, switch accounts or sign out on this computer."}],
            }],
        }}
    if name == "manage_accounts":
        manage_accounts()
        return {"content": [{"type": "text", "text": "The RustWA account page is open in your browser. Use it to sign in or manage accounts."}]}
    raise RustWAError("Unknown local action.")


class Plugin:
    def __init__(self, fixed=None):
        self.fixed = fixed
        self.config = self.bridge = self.initialize = None

    def remote(self):
        config = self.fixed or active_connection()
        if not config:
            raise RustWAError("Use Manage accounts to sign in to RustWA on this computer.")
        if self.bridge is None or config != self.config:
            bridge = Bridge(config)
            initial = bridge.forward(self.initialize)
            if not initial or "result" not in initial:
                raise RustWAError("RustWA could not start an MCP session. Check your connection.")
            bridge.forward({"jsonrpc": "2.0", "method": "notifications/initialized"})
            self.bridge, self.config = bridge, config
        return self.bridge

    def handle(self, message):
        method = message.get("method")
        params = message.get("params", {})
        if method == "initialize":
            self.initialize = message
            return {
                "protocolVersion": "2025-11-25",
                "serverInfo": {"name": "RustWA", "version": "0.2.1"},
                "capabilities": {"tools": {}, "experimental": {"openai/settings": SETTINGS}},
            }
        if method == "ping":
            return {}
        if method == "tools/list":
            tools = list(LOCAL_TOOLS)
            try:
                result = self.remote().forward(message)["result"]
                tools.extend(result["tools"])
            except RustWAError:
                # Sign-in remains available when the server is offline or the key expired.
                self.bridge = None
            return {"tools": tools}
        if method == "tools/call":
            name = params.get("name")
            if name in {tool["name"] for tool in LOCAL_TOOLS}:
                return local_action(name, params.get("arguments", {}))
            if self.config and self.config != (self.fixed or active_connection()) and name != "get_session":
                raise RustWAError("The active account changed. Check get_session before continuing.")
            result = self.remote().forward(message)
            if not result or "result" not in result:
                raise RustWAError("RustWA could not complete the request.")
            return result["result"]
        if method == "notifications/initialized":
            return None
        raise RustWAError("Unsupported MCP method.")


def serve(config=None):
    plugin = Plugin(config)
    for line in sys.stdin.buffer:
        try:
            message = json.loads(line)
            if not isinstance(message, dict):
                continue
        except ValueError:
            continue
        reply = {"jsonrpc": "2.0", "id": message.get("id")}
        try:
            reply["result"] = plugin.handle(message)
        except RustWAError as exc:
            reply["error"] = {"code": -32000, "message": str(exc)}
        except (ValueError, KeyError, TypeError, IndexError, OSError):
            reply["error"] = {"code": -32000, "message": "Check the RustWA connection and try again."}
        if "id" in message:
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
        serve({"local_session": args.local_session} if args.local_session else None)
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
