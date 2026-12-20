"""End-to-end stdio transport test verifying stdout JSON-RPC cleanliness and stderr JSON logs."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "routing.yaml"


async def test_stdio_mode_stdout_is_pure_jsonrpc_and_logs_go_to_stderr() -> None:
    env = {
        **os.environ,
        "MCP_TRANSPORT": "stdio",
        "ROUTING_CONFIG_PATH": str(CONFIG_PATH),
        "LAYA_ENGINE_URL": "http://127.0.0.1:1",
    }

    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "laya_mcp",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=env,
    )
    assert proc.stdin is not None
    assert proc.stdout is not None
    assert proc.stderr is not None

    try:
        init_msg = (
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2025-03-26",
                        "capabilities": {},
                        "clientInfo": {"name": "stdio-test", "version": "1.0"},
                    },
                }
            )
            + "\n"
        )
        proc.stdin.write(init_msg.encode("utf-8"))
        await proc.stdin.drain()

        init_line = await asyncio.wait_for(proc.stdout.readline(), timeout=10.0)
        init_reply = json.loads(init_line.decode("utf-8"))
        assert init_reply["jsonrpc"] == "2.0"
        assert init_reply["id"] == 1
        assert init_reply["result"]["serverInfo"]["name"] == "laya-mcp"

        initialized_note = (
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n"
        )
        list_msg = (
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}) + "\n"
        )
        proc.stdin.write((initialized_note + list_msg).encode("utf-8"))
        await proc.stdin.drain()

        list_line = await asyncio.wait_for(proc.stdout.readline(), timeout=10.0)
        tools_reply = json.loads(list_line.decode("utf-8"))
        assert tools_reply["jsonrpc"] == "2.0"
        assert tools_reply["id"] == 2
        tool_names = {t["name"] for t in tools_reply["result"]["tools"]}
        assert tool_names == {
            "route_request",
            "get_routing_config",
            "laya_decide",
            "laya_health",
            "get_skill",
        }

        proc.stdin.close()
        remaining_stdout = await asyncio.wait_for(proc.stdout.read(), timeout=5.0)
        stderr_bytes = await asyncio.wait_for(proc.stderr.read(), timeout=5.0)
        await asyncio.wait_for(proc.wait(), timeout=5.0)

        # Ensure no stray non-JSON output leaked onto stdout
        for extra_line in remaining_stdout.decode("utf-8").splitlines():
            if extra_line.strip():
                assert json.loads(extra_line).get("jsonrpc") == "2.0"

        # Every non-empty line on stderr must be valid structured JSON
        stderr_lines = [line for line in stderr_bytes.decode("utf-8").splitlines() if line.strip()]
        assert stderr_lines, "Expected startup JSON log on stderr"
        parsed_stderr = [json.loads(line) for line in stderr_lines]
        assert any(entry.get("event") == "startup" for entry in parsed_stderr)
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
