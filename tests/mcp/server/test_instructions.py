"""Guard: the server instructions must not name tools or arguments that do not exist.

The instructions are the first thing an agent reads about this server, and they
drifted behind the tools once already - they described a read-only server long
after the write tools landed. A stale tool name there sends agents looking for
something that is not registered.
"""

import re

import pytest
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.tools import Tool

from mcp_tracker.mcp.context import AppContext
from mcp_tracker.mcp.params import instructions
from mcp_tracker.mcp.server import create_mcp_server
from tests.mcp.conftest import create_test_settings

# Backticked names in the instructions that are arguments, fields or literals
# rather than tools.
NON_TOOL_NAMES = frozenset(
    {
        "page",
        "per_page",
        "cursor",
        "next_cursor",
        "fields",
        "version",
        "summonees",
        "maillistSummonees",
        "boards",
        "queue",
        "@login",
        "text",
        "hits",
        "pages",
        "comment",
        "links",
        "project",
        "shortId",
        "parent_entity",
        # A literal queue key used as an example, not a tool.
        "SOMEPROJECT",
    }
)


def _quoted_names(text: str) -> set[str]:
    return set(re.findall(r"`([A-Za-z_@][A-Za-z_]*)`", text))


class TestInstructions:
    @pytest.fixture
    def tool_names(self, mcp_server: MCPServer[AppContext]) -> set[str]:
        return {tool.name for tool in mcp_server._tool_manager.list_tools()}

    def test_every_named_tool_exists(
        self, mcp_server: MCPServer[AppContext], tool_names: set[str]
    ) -> None:
        named = _quoted_names(mcp_server.instructions or "") - NON_TOOL_NAMES
        assert named, "no tool names quoted in the instructions - the sweep is vacuous"
        assert named <= tool_names, (
            f"instructions name tools that are not registered: "
            f"{sorted(named - tool_names)}"
        )

    @pytest.mark.parametrize(
        ("tool_name", "argument"),
        [
            ("issue_update", "version"),
            ("issue_add_comment", "summonees"),
            ("issue_update_comment", "summonees"),
            ("issues_find", "fields"),
            ("queues_get_all", "fields"),
            ("boards_get_all", "fields"),
            ("boards_get_all", "queue"),
            ("board_get", "fields"),
            ("board_get_sprints", "fields"),
            ("issue_get_changelog", "cursor"),
        ],
    )
    def test_arguments_the_instructions_promise_exist(
        self, mcp_server: MCPServer[AppContext], tool_name: str, argument: str
    ) -> None:
        tools: list[Tool] = mcp_server._tool_manager.list_tools()
        tool = next(t for t in tools if t.name == tool_name)

        assert argument in (tool.parameters or {}).get("properties", {})

    @pytest.mark.parametrize(
        ("upload_enabled", "read_only", "entities_enabled"),
        [
            (True, False, True),
            (True, False, False),
            (False, False, True),
            (True, True, True),
        ],
    )
    def test_upload_guidance_matches_registered_tools(
        self, upload_enabled: bool, read_only: bool, entities_enabled: bool
    ) -> None:
        settings = create_test_settings(
            attachment_upload_enabled=upload_enabled,
            read_only=read_only,
            entities_enabled=entities_enabled,
        )
        server = create_mcp_server(settings)
        tools = {tool.name for tool in server._tool_manager.list_tools()}
        guidance = (server.instructions or "").split("## Local file uploads", 1)[1]
        assert _quoted_names(guidance) == {
            tool
            for tool in tools
            if tool.endswith("add_attachment_local")
            or tool == "attachment_add_temporary_local"
        }
        if upload_enabled and not read_only:
            assert 'file_path="2.txt"' in guidance
        else:
            assert "unavailable" in guidance

    def test_write_capability_is_mentioned(self) -> None:
        """The instructions described a read-only server long after writes landed."""
        assert "Create and edit issues" in instructions
