"""The skill and the plugin stay true to the server they describe."""

import json
import re
from pathlib import Path

import pytest
from mcp import Client

from tekmeria.contract.audit_models import FLAG_NAMES, VERDICTS
from tekmeria.contract.citations import parse_answer_text

ROOT = Path(__file__).resolve().parents[1]
SKILL_DIR = ROOT / "skills" / "biomedical-evidence"
SKILL = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")


def _manifest(name: str) -> dict[str, object]:
    return json.loads((ROOT / ".claude-plugin" / name).read_text(encoding="utf-8"))


def test_the_skill_is_named_after_its_folder_and_describes_itself() -> None:
    header = re.match(r"---\nname: (.+)\ndescription: (.+)\n---\n", SKILL)
    assert header, "SKILL.md needs a name and a one-line description"
    assert header.group(1) == SKILL_DIR.name
    assert len(header.group(2)) <= 1024  # the format's limit


@pytest.mark.anyio
async def test_the_skill_names_only_real_tools_and_arguments(client: Client) -> None:
    tools = {tool.name: tool for tool in (await client.list_tools()).tools}
    named = set(re.findall(r"`((?:search|fetch|audit|resolve|describe)_[a-z_]+)`", SKILL))
    assert {"search_literature", "fetch_passages", "audit_answer"} <= named <= set(tools)
    arguments = {arg for tool in tools.values() for arg in tool.input_schema["properties"]}
    used = set(re.findall(r"`([a-z_]+): ", SKILL))
    assert used and used <= arguments


def test_the_skill_covers_every_verdict() -> None:
    assert all(f"`{verdict}`" in SKILL for verdict in VERDICTS)
    assert {"retracted", "preprint"} <= set(FLAG_NAMES)


def test_the_skill_holds_no_handle_shaped_text() -> None:
    # A model that repeats an example would be counted as fabricating (see test_instructions).
    assert all(not claim.citations for claim in parse_answer_text(SKILL))


def test_the_plugin_runs_the_released_server() -> None:
    plugin, marketplace = _manifest("plugin.json"), _manifest("marketplace.json")
    assert plugin["mcpServers"] == {"tekmeria": {"command": "uvx", "args": ["tekmeria"]}}
    assert marketplace["plugins"][0]["name"] == plugin["name"]  # type: ignore[index]
