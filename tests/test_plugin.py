import json
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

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
                                 "send_message", "manage_accounts", "settings.read", "settings.update"})
        settings = self.initialized["capabilities"]["experimental"]["openai/settings"]
        initial = self.call(settings["readTool"], {})["structuredContent"]
        self.assertEqual(initial["values"]["login_url"], SERVER + "/agent/login")
        self.assertEqual(initial["layout"][0]["items"][1]["tool"], "manage_accounts")
        url = "https://example.org/agent/login"
        self.call(settings["updateTool"], {"set": {"login_url": url}})
        self.assertEqual(self.call(settings["readTool"], {})["structuredContent"]["values"]["login_url"], url)
        self.assertEqual(client.accounts()["accounts"][0]["id"], "support")

    def test_read_only_account_blocks_send_before_forwarding(self):
        client.save({"accounts": [{"id": "support", "server": SERVER}], "active": 0})
        with patch.object(self.plugin, "remote") as remote:
            forward = remote.return_value.forward
            forward.return_value = {"result": {"tools": [{"name": "list_messages"}]}}
            with self.assertRaisesRegex(client.RustWAError, "Sending is disabled"):
                self.call("send_message", {"recipient": "test", "text": "test"})
            forward.assert_called_once()
            self.assertEqual(forward.call_args.args[0]["method"], "tools/list")
