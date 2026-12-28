"""Check public RustWA source for client-facing routes and tools without running it."""
import json
import re
import subprocess


def fetch(path):
    return subprocess.check_output(
        ["gh", "api", "-H", "Accept: application/vnd.github.raw+json",
         ("repos/Tapuz97/RustWA/" + path).rstrip("/")], timeout=45,
    ).decode("utf-8")


def check(agent, login):
    routes = [
        (agent, "nest", "/agent", ""),
        (agent, "route_service", "/mcp", ""),
        (agent, "route", "/api/v1/accounts", "get"),
        (agent, "route", "/api/v1/session", "get"),
        (agent, "route", "/api/v1/sessions/{id}/agent-key", "get"),
        (agent, "route", "/login/revoke", "post"),
        (login, "route", "/login", "get"),
        (login, "route", "/login/token", "post"),
    ]
    missing = []
    for source, method, path, verb in routes:
        pattern = rf'\.{method}\s*\(\s*"{re.escape(path)}"\s*,\s*'
        if verb:
            pattern += rf"{verb}\s*\("
        if not re.search(pattern, source):
            missing.append(path)
    for tool in ("get_session", "list_chats", "list_messages", "send_message"):
        if not re.search(rf"\basync\s+fn\s+{tool}\s*\(", agent):
            missing.append(tool)
    if missing:
        raise ValueError("Review RustWA compatibility for " + ", ".join(missing))


if __name__ == "__main__":
    info = json.loads(fetch(""))
    if (info["id"], info["owner"]["id"]) != (1504521737, 103029727):
        raise ValueError("Review RustWA repository ownership")
    revision = json.loads(fetch("commits/main"))["sha"]
    if not re.fullmatch("[0-9a-f]{40}", revision):
        raise ValueError("Unexpected RustWA revision")
    print("Checking public RustWA revision", revision)
    check(fetch("contents/src/agent.rs?ref=" + revision),
          fetch("contents/src/agent/login.rs?ref=" + revision))
    print("Expected agent routes and tool names found.")
