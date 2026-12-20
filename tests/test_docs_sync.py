"""Mechanical sync checks ensuring docs stay aligned with MCP tools and env vars."""

from __future__ import annotations

import ast
from pathlib import Path

import httpx

from laya_mcp.config_impl.yaml_config_loader_impl import load_routing_config
from laya_mcp.engine_impl.http_decision_engine_impl import HttpDecisionEngine
from laya_mcp.mcp_impl.mcp_server_impl import create_mcp_server
from laya_mcp.routing_impl.laya_router_impl import LayaRouter

REPO_ROOT = Path(__file__).resolve().parent.parent
README_PATH = REPO_ROOT / "README.md"
ENV_EXAMPLE_PATH = REPO_ROOT / ".env.example"
SRC_DIR = REPO_ROOT / "src" / "laya_mcp"
CONFIG_PATH = REPO_ROOT / "config" / "routing.yaml"


def _extract_package_env_vars() -> set[str]:
    """Extract all literal environment variable names read via os.environ.get(...) in src/laya_mcp."""
    env_vars: set[str] = set()
    for py_file in sorted(SRC_DIR.rglob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "get"
                and isinstance(node.func.value, ast.Attribute)
                and node.func.value.attr == "environ"
                and node.args
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)
            ):
                env_vars.add(node.args[0].value)
    return env_vars


async def test_all_mcp_tools_are_documented_in_readme() -> None:
    config = load_routing_config(CONFIG_PATH)
    client = HttpDecisionEngine(
        base_url="http://mock-laya:8000",
        transport=httpx.MockTransport(lambda _req: httpx.Response(200, json={"status": "ok"})),
    )
    server = create_mcp_server(LayaRouter(config=config, engine_client=client))
    try:
        tools = await server.list_tools()
        readme = README_PATH.read_text(encoding="utf-8")
        missing = [tool.name for tool in tools if f"`{tool.name}`" not in readme]
        assert not missing, f"MCP tools missing from README.md: {missing}"
    finally:
        await client.aclose()


def test_all_server_env_vars_are_documented() -> None:
    env_vars = _extract_package_env_vars()
    assert env_vars, "Expected at least one os.environ.get(...) call in src/laya_mcp"

    readme = README_PATH.read_text(encoding="utf-8")
    env_example = ENV_EXAMPLE_PATH.read_text(encoding="utf-8")

    missing_in_readme = sorted(var for var in env_vars if f"`{var}`" not in readme)
    missing_in_env_example = sorted(var for var in env_vars if f"{var}=" not in env_example)

    assert not missing_in_readme, f"Env vars missing from README.md: {missing_in_readme}"
    assert not missing_in_env_example, (
        f"Env vars missing from .env.example: {missing_in_env_example}"
    )
