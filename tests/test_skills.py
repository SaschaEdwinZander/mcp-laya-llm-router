"""Tests for Skills over MCP (Resources, Prompts, get_skill tool, and loader)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from mcp.server.mcpserver.exceptions import ToolError

from laya_mcp.config_impl.yaml_config_loader_impl import load_routing_config
from laya_mcp.engine_impl.http_decision_engine_impl import HttpDecisionEngine
from laya_mcp.mcp_impl.mcp_server_impl import create_mcp_server
from laya_mcp.routing_impl.laya_router_impl import LayaRouter
from laya_mcp.skills_impl.filesystem_skill_repository_impl import load_skills, resolve_skills_dir

CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "routing.yaml"
SKILLS_DIR = Path(__file__).resolve().parent.parent / "skills"


def _parse_tool_result(result: Any) -> dict[str, Any]:
    structured = getattr(result, "structured_content", None)
    if isinstance(structured, dict):
        return dict(structured)
    if isinstance(result, dict):
        return result
    raise AssertionError(f"Unexpected tool result shape: {result!r}")


def _make_server(skills_dir: Path = SKILLS_DIR) -> tuple[Any, HttpDecisionEngine]:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"status": "ok", "loaded": ["multilingual"]})

    config = load_routing_config(CONFIG_PATH)
    client = HttpDecisionEngine(
        base_url="http://mock-laya:8000",
        transport=httpx.MockTransport(handler),
    )
    server = create_mcp_server(
        LayaRouter(config=config, engine_client=client),
        skills=load_skills(skills_dir),
    )
    return server, client


def test_resolve_skills_dir_and_load_skills_edge_cases(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    custom = tmp_path / "custom-skills"
    monkeypatch.setenv("SKILLS_DIR", str(custom))
    assert resolve_skills_dir() == custom
    assert load_skills() == {}

    monkeypatch.delenv("SKILLS_DIR", raising=False)
    monkeypatch.chdir(tmp_path)
    assert resolve_skills_dir() == Path("/skills")

    local = tmp_path / "skills"
    plain_skill = local / "plain-skill"
    plain_skill.mkdir(parents=True)
    (plain_skill / "SKILL.md").write_text("# Plain skill without frontmatter\n", encoding="utf-8")
    non_mapping_fm = local / "weird-fm"
    non_mapping_fm.mkdir(parents=True)
    (non_mapping_fm / "SKILL.md").write_text("---\n- not-a-dict\n---\nBody\n", encoding="utf-8")
    unclosed_fm = local / "unclosed-fm"
    unclosed_fm.mkdir(parents=True)
    (unclosed_fm / "SKILL.md").write_text("---\nname: x\nno closing fence\n", encoding="utf-8")

    assert resolve_skills_dir() == Path("skills")
    loaded = load_skills()
    assert set(loaded.keys()) == {"plain-skill", "weird-fm", "unclosed-fm"}
    assert loaded["plain-skill"].description == ""
    assert loaded["plain-skill"].uri == "skill://plain-skill"


async def test_mcp_exposes_model_catalog_and_truncation_recheck_over_tool_resources_and_prompts() -> (
    None
):
    server, client = _make_server()
    try:
        # 1. Tool: list all skills
        listed = _parse_tool_result(await server.call_tool("get_skill", {}))
        names = [item["name"] for item in listed["skills"]]
        assert names == ["model-catalog", "truncation-recheck"]

        # 2. Tool: read each skill
        mc_doc = _parse_tool_result(await server.call_tool("get_skill", {"name": "model-catalog"}))
        assert mc_doc["uri"] == "skill://model-catalog"
        assert "model_catalog" in mc_doc["content"]

        tr_doc = _parse_tool_result(
            await server.call_tool("get_skill", {"name": "truncation-recheck"})
        )
        assert tr_doc["uri"] == "skill://truncation-recheck"
        assert "truncated" in tr_doc["content"]
        assert "max(D1.tier, D2.tier)" in tr_doc["content"]

        # 3. Tool: unknown skill raises ToolError
        with pytest.raises(ToolError, match="Unknown skill"):
            await server.call_tool("get_skill", {"name": "does-not-exist"})

        # 4. MCP Resources: skill://index and skill://{name}
        index_contents = await server.read_resource("skill://index")
        index_items = json.loads(index_contents[0].content)
        assert [item["name"] for item in index_items] == ["model-catalog", "truncation-recheck"]

        skill_contents = await server.read_resource("skill://truncation-recheck")
        assert "Truncation Recheck Skill" in skill_contents[0].content

        with pytest.raises(Exception, match="Unknown skill"):
            await server.read_resource("skill://unknown-skill")

        # 5. MCP Prompts: skill-model-catalog & skill-truncation-recheck
        prompts = await server.list_prompts()
        prompt_names = {p.name for p in prompts}
        assert {"skill-model-catalog", "skill-truncation-recheck"}.issubset(prompt_names)

        prompt_result = await server.get_prompt("skill-truncation-recheck", {})
        assert len(prompt_result.messages) == 1
        assert "Truncation Recheck Skill" in prompt_result.messages[0].content.text
    finally:
        await client.aclose()
