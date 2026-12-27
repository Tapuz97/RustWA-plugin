import json
import tempfile
import threading
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import urlopen

import account_page
import client


ROOT = Path(__file__).resolve().parents[1]
SERVER = "https://example.org/rustwa"


class PluginTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        directory = stack.enter_context(tempfile.TemporaryDirectory())
        stack.enter_context(patch.object(client, "CONFIG", Path(directory) / "agent.json"))
        stack.enter_context(patch.dict("os.environ", {"RUSTWA_LOGIN_URL": ""}))
        stack.enter_context(patch.object(client, "request", side_effect=AssertionError("Unexpected network request")))
        self.plugin = client.Plugin()
        self.initialized = self.plugin.handle({"method": "initialize", "params": {}})

    def call(self, name, arguments):
        return self.plugin.handle({
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        })

    def test_standalone_package(self):
        manifest = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))
        marketplace = json.loads((ROOT / ".agents/plugins/marketplace.json").read_text(encoding="utf-8"))
        entry = marketplace["plugins"][0]
        self.assertEqual(entry["name"], manifest["name"])
        self.assertEqual((ROOT / entry["source"]["path"]).resolve(), ROOT)
        self.assertEqual(self.initialized["serverInfo"]["version"], manifest["version"])
        settings = manifest["extensions"]["com.openai"]
        for asset in (settings["onboardingSkill"], settings["interface"]["logo"],
                      settings["interface"]["composerIcon"], "skills/rustwa/SKILL.md", "LICENSE"):
            self.assertTrue((ROOT / asset).is_file(), asset)
        servers = json.loads((ROOT / "mcp.json").read_text(encoding="utf-8"))["mcpServers"]
        self.assertEqual(servers["rustwa"]["args"], ["${PLUGIN_ROOT}/client.py", "serve"])
        self.assertTrue((ROOT / "client.py").is_file())

    def test_offline_discovery_and_settings(self):
        client.save({"accounts": [{"id": "support", "server": SERVER}], "active": 0})
        tools = self.plugin.handle({"method": "tools/list", "params": {}})["tools"]
        names = {tool["name"] for tool in tools}
        self.assertEqual(names, {"list_accounts", "get_session", "list_chats", "list_messages",
                                 "send_message", "login", "manage_accounts", "settings.read", "settings.update"})
        settings = self.initialized["capabilities"]["experimental"]["openai/settings"]
        initial = self.call(settings["readTool"], {})["structuredContent"]
        self.assertEqual(initial["values"]["login_url"], SERVER + "/agent/login")
        self.assertEqual([item["tool"] for item in initial["layout"][0]["items"] if item["kind"] == "tool"],
                         ["login", "manage_accounts"])
        url = "https://example.org/agent/login"
        self.call(settings["updateTool"], {"set": {"login_url": url}})
        self.assertEqual(self.call(settings["readTool"], {})["structuredContent"]["values"]["login_url"], url)
        self.assertEqual(client.accounts()["accounts"][0]["id"], "support")

    def browser_destination(self, tool):
        opened = threading.Event()
        with patch("webbrowser.open", side_effect=lambda _: opened.set()) as browser:
            self.call(tool, {})
            self.assertTrue(opened.wait(2), f"{tool} did not open a browser")
            browser.assert_called_once()
            return urlsplit(browser.call_args.args[0])

    def test_login_opens_saved_server_directly(self):
        url = SERVER + "/agent/login"
        self.call("settings.update", {"set": {"login_url": url}})
        destination = self.browser_destination("login")
        self.assertEqual(destination._replace(query="").geturl(), url)
        params = parse_qs(destination.query)
        self.assertRegex(params["redirect_uri"][0], r"^http://127\.0\.0\.1:\d+/callback$")
        self.assertIn("state", params)
        self.assertIn("code_challenge", params)

    def test_successful_login_refresh_does_not_replay_callback(self):
        self.call("settings.update", {"set": {"login_url": SERVER + "/agent/login"}})
        params = parse_qs(self.browser_destination("login").query)
        callback = params["redirect_uri"][0] + "?" + urlencode({"state": params["state"][0], "code": "test"})
        entry = {"id": "support", "server": SERVER, "connection_id": "example"}
        with patch.object(client.BrowserLogin, "exchange", return_value=[entry]) as exchange:
            with urlopen(callback, timeout=2) as response:
                result_url = response.geturl()
                self.assertNotIn("code=", result_url)
                self.assertIn(b"Account connected.", response.read())
            with urlopen(result_url, timeout=2) as response:
                self.assertIn(b"Account connected.", response.read())
            exchange.assert_called_once_with("test")
        self.assertEqual(client.accounts()["accounts"], [entry])

    def test_repeat_login_replaces_only_matching_grant_and_preserves_active(self):
        original = {"id": "support", "server": SERVER, "connection_id": "first"}
        duplicate = {**original, "connection_id": "duplicate"}
        sibling = {**original, "id": "sales"}
        manual = {"id": "support", "server": SERVER}
        other_server = {**original, "server": "https://other.example.org/rustwa"}
        replacement = {**original, "connection_id": "latest"}
        client.save({"accounts": [manual, original, sibling, other_server, duplicate], "active": 4})

        retired = []

        def revoke(account):
            saved = client.accounts()
            self.assertEqual(saved["accounts"][saved["active"]], replacement)
            self.assertNotIn(account, saved["accounts"])
            retired.append(account)

        self.assertTrue(account_page.save_connections(client.accounts, client.save, revoke, [replacement]))
        saved = client.accounts()
        self.assertCountEqual(saved["accounts"], [manual, replacement, sibling, other_server])
        self.assertEqual(saved["accounts"][saved["active"]], replacement)
        self.assertCountEqual(retired, [original, duplicate])

    def test_repeat_login_keeps_manual_default(self):
        manual = {"id": "business", "server": "https://other.example.org/rustwa"}
        original = {"id": "business", "server": SERVER, "connection_id": "first"}
        replacement = {**original, "connection_id": "latest"}
        client.save({"accounts": [manual, original], "active": 0})
        revoke = Mock()
        self.assertTrue(account_page.save_connections(client.accounts, client.save, revoke, [replacement]))
        saved = client.accounts()
        self.assertCountEqual(saved["accounts"], [manual, replacement])
        self.assertEqual(saved["accounts"][saved["active"]], manual)
        revoke.assert_called_once_with(original)

    def test_failed_cleanup_does_not_revoke_the_new_login(self):
        original = {"id": "support", "server": SERVER, "connection_id": "first"}
        replacement = {**original, "connection_id": "latest"}
        client.save({"accounts": [original], "active": 0})
        with patch.object(client.BrowserLogin, "exchange", return_value=[replacement]), \
                patch.object(client, "revoke", side_effect=client.RustWAError("Unavailable")) as revoke:
            params = parse_qs(self.browser_destination("login").query)
            callback = params["redirect_uri"][0] + "?" + urlencode({"state": params["state"][0], "code": "test"})
            with urlopen(callback, timeout=2) as response:
                self.assertIn(b"Account connected.", response.read())
            revoke.assert_called_once_with(original)
        self.assertEqual(client.accounts()["accounts"], [replacement])

    def test_login_without_url_opens_account_manager(self):
        destination = self.browser_destination("login")
        self.assertEqual(destination.hostname, "127.0.0.1")
        with urlopen(destination.geturl(), timeout=2) as response:
            page = response.read()
            self.assertIn(b'name="login_url" value=""', page)
            self.assertIn(b'Connect with an existing agent key', page)

    def test_manage_accounts_remains_separate_from_login(self):
        self.call("settings.update", {"set": {"login_url": SERVER + "/agent/login"}})
        destination = self.browser_destination("manage_accounts")
        self.assertEqual(destination.hostname, "127.0.0.1")
        with urlopen(destination.geturl(), timeout=2) as response:
            page = response.read()
            self.assertIn(b'name="login_url" value="' + (SERVER + "/agent/login").encode(), page)
            self.assertIn(b'Connect with an existing agent key', page)

    def test_read_only_account_blocks_send_before_forwarding(self):
        client.save({"accounts": [{"id": "support", "server": SERVER}], "active": 0})
        with patch.object(self.plugin, "remote") as remote:
            forward = remote.return_value.forward
            forward.return_value = {"result": {"tools": [{"name": "list_messages"}]}}
            with self.assertRaisesRegex(client.RustWAError, "Sending is disabled"):
                self.call("send_message", {"recipient": "test", "text": "test"})
            forward.assert_called_once()
            self.assertEqual(forward.call_args.args[0]["method"], "tools/list")
