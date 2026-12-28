"""Exercise local stdio discovery without credentials, host applications or sign-in."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


def load(path):
    return json.loads((ROOT / path).read_bytes())


class ClientManifests(unittest.TestCase):
    def test_manifests_and_local_discovery(self):
        plugin = load("plugin.json")
        overlay = load(".codex-plugin/plugin.json")
        for field, value in plugin["extensions"]["com.openai"].items():
            self.assertEqual(overlay[field], value)
        self.assertEqual(overlay["mcpServers"], "./mcp.json")
        self.assertEqual(overlay["skills"], "./skills/")
        for folder in ("rustwa", "rustwa-setup"):
            self.assertTrue((ROOT / "skills" / folder / "SKILL.md").is_file())

        for path, variable in (
            ("plugin.json", "${PLUGIN_ROOT}"),
            (".codex-plugin/plugin.json", "${PLUGIN_ROOT}"),
            (".claude-plugin/plugin.json", "${CLAUDE_PLUGIN_ROOT}"),
            (".cursor-plugin/plugin.json", "${CURSOR_PLUGIN_ROOT}"),
            ("gemini-extension.json", "${extensionPath}"),
        ):
            with self.subTest(path=path):
                manifest = load(path)
                for field in ("name", "version", "description"):
                    self.assertEqual(manifest[field], plugin[field])
                config = load("mcp.json") if variable == "${PLUGIN_ROOT}" else manifest
                expected = {"command": "python3", "args": [variable + "/client.py", "serve"]}
                if variable == "${PLUGIN_ROOT}":
                    expected.update(type="stdio", cwd=variable)
                self.assertEqual(config["mcpServers"], {"rustwa": expected})
                self.check_discovery(config["mcpServers"]["rustwa"], variable, plugin["version"])

    def check_discovery(self, server, variable, version):
        messages = [
            {"id": 1, "method": "initialize", "params": {
                "protocolVersion": "2025-11-25", "capabilities": {},
                "clientInfo": {"name": "offline-test", "version": "1.0.0"}}},
            {"method": "notifications/initialized"},
            {"id": 2, "method": "tools/list", "params": {}},
        ]
        payload = "".join(json.dumps({"jsonrpc": "2.0", **m}) + "\n" for m in messages)
        with tempfile.TemporaryDirectory() as home:
            install = Path(home) / "plugin with spaces"
            install.mkdir()
            for script in ("client.py", "account_page.py"):
                shutil.copyfile(ROOT / script, install / script)
            args = [arg.replace(variable, str(install)) for arg in server["args"]]
            env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "TEMP", "TMP") if k in os.environ}
            env.update(HOME=home, USERPROFILE=home)
            # Use the CI matrix interpreter even on Windows without a python3 alias.
            result = subprocess.run(
                [sys.executable, "-B", *args], cwd=install if "cwd" in server else home,
                env=env, input=payload, capture_output=True, text=True, timeout=15, check=True,
            )
            self.assertFalse((Path(home) / ".rustwa").exists())
        init, listing = map(json.loads, result.stdout.splitlines())
        self.assertEqual([init["id"], listing["id"]], [1, 2])
        self.assertEqual(init["result"]["serverInfo"]["version"], version)
        self.assertEqual({tool["name"] for tool in listing["result"]["tools"]}, {
            "login", "manage_accounts", "settings.read", "settings.update", "list_accounts",
            "get_session", "list_chats", "list_messages", "send_message",
        })
