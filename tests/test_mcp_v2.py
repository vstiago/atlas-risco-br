"""End-to-end tests for Stateless MCP v2 server (mcp>=2.3.0) across all 6 read-only tools."""

from __future__ import annotations

import json
from typing import Any

import pytest
from mcp.server import MCPServer

from atlas_risco import mcp_server


def _extract_payload(call_result: Any) -> dict[str, Any]:
    assert not getattr(call_result, "is_error", False), f"MCP tool failed: {call_result}"
    if getattr(call_result, "structured_content", None):
        return dict(call_result.structured_content)
    txt = call_result.content[0].text
    return dict(json.loads(txt))


@pytest.mark.asyncio
async def test_mcp_v2_server_lists_and_runs_all_six_tools() -> None:
    assert isinstance(mcp_server.mcp, MCPServer)
    tools = await mcp_server.mcp.list_tools()
    tool_names = {t.name for t in tools}
    assert tool_names == {
        "check_location_risk",
        "get_municipality_risk_profile",
        "list_disaster_history",
        "get_critical_exposure",
        "get_active_alerts",
        "get_dataset_status",
    }
    for t in tools:
        assert t.annotations is not None
        assert t.annotations.read_only_hint is True
        assert t.annotations.destructive_hint is False

    r_status = _extract_payload(await mcp_server.mcp.call_tool("get_dataset_status", {}))
    assert r_status["safety_notice"]["emergency_contacts"]["defesa_civil"] == "199"
    assert len(r_status["pilot_municipalities"]) == 6

    r_prof = _extract_payload(
        await mcp_server.mcp.call_tool("get_municipality_risk_profile", {"muni_query": "2704302"})
    )
    assert r_prof["code_muni"] == 2704302
    assert r_prof["hazard_counts_by_category"].get("erosion_subsidence", 0) > 0

    r_hist = _extract_payload(
        await mcp_server.mcp.call_tool(
            "list_disaster_history",
            {"muni_query": "Porto Alegre", "uf": "RS", "since_year": 2023},
        )
    )
    assert r_hist["total_matching_records"] > 0

    r_exp = _extract_payload(
        await mcp_server.mcp.call_tool(
            "get_critical_exposure", {"muni_query": "Recife", "uf": "PE"}
        )
    )
    assert r_exp["censo_2022_total_population"] > 0

    r_alerts = _extract_payload(
        await mcp_server.mcp.call_tool(
            "get_active_alerts", {"muni_query": "3303906", "offline": True}
        )
    )
    assert r_alerts["offline_mode"] is True
    assert len(r_alerts["provenance"]) >= 4

    r_check = _extract_payload(
        await mcp_server.mcp.call_tool(
            "check_location_risk", {"lat": -20.1422, "lon": -44.2008}
        )
    )
    assert r_check["resolved_location"]["code_muni"] == 3109006
    assert r_check["safety_notice"]["emergency_contacts"]["bombeiros"] == "193"
