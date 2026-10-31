"""Unit tests for the MCP client core (no real subprocess or network)."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from app.agent import mcp_client as mc


# ---------------------------------------------------------------------------
# Config parsing
# ---------------------------------------------------------------------------

def test_parse_config_detects_transports():
    raw = {
        "servers": {
            "local": {"command": "npx", "args": ["-y", "pkg"]},
            "remote": {"url": "https://example.com/mcp"},
            "legacy": {"transport": "sse", "url": "https://example.com/sse"},
        }
    }
    configs = {c.name: c for c in mc.parse_config(raw)}
    assert configs["local"].transport == "stdio"
    assert configs["remote"].transport == "http"
    assert configs["legacy"].transport == "sse"
    assert configs["local"].args == ["-y", "pkg"]


def test_parse_config_accepts_bare_mapping():
    configs = mc.parse_config({"one": {"command": "uvx"}})
    assert [c.name for c in configs] == ["one"]


def test_parse_config_accepts_opencode_shape():
    """OpenCode's {"mcp": {...}} document with type: remote must work as-is."""
    raw = {
        "$schema": "https://opencode.ai/config.json",
        "mcp": {
            "stitch": {
                "type": "remote",
                "url": "https://stitch.googleapis.com/mcp",
                "enabled": True,
                "headers": {"X-Goog-Api-Key": "key"},
            }
        },
    }
    configs = mc.parse_config(raw)
    assert len(configs) == 1
    config = configs[0]
    assert config.name == "stitch"
    assert config.transport == "http"
    assert config.url == "https://stitch.googleapis.com/mcp"
    assert config.headers == {"X-Goog-Api-Key": "key"}
    assert config.enabled is True


def test_parse_config_local_type_is_stdio():
    config = mc.parse_config({"mcp": {"local": {"type": "local", "command": "uvx"}}})[0]
    assert config.transport == "stdio"


def test_parse_config_servers_key_wins_over_mcp():
    raw = {"servers": {"a": {"command": "x"}}, "mcp": {"b": {"command": "y"}}}
    assert [c.name for c in mc.parse_config(raw)] == ["a"]



def test_parse_config_defaults():
    config = mc.parse_config({"a": {"command": "x"}})[0]
    assert config.enabled is True
    assert config.read_only_tools == []
    assert config.allow_outside_workspace is False
    assert config.timeout == mc.DEFAULT_CALL_TIMEOUT


def test_parse_config_rejects_bad_entries():
    with pytest.raises(mc.MCPConfigError):
        mc.parse_config({"servers": {"bad": {"args": []}}})  # no command/url
    with pytest.raises(mc.MCPConfigError):
        mc.parse_config({"servers": {"a__b": {"command": "x"}}})  # reserved separator
    with pytest.raises(mc.MCPConfigError):
        mc.parse_config({"servers": {"a": {"command": "x", "args": "nope"}}})
    with pytest.raises(mc.MCPConfigError):
        mc.parse_config({"servers": {"a": {"command": "x", "timeout": 0}}})
    with pytest.raises(mc.MCPConfigError):
        mc.parse_config(["not", "a", "dict"])


def test_load_config_missing_file_is_empty(tmp_path):
    assert mc.load_config(tmp_path / "nope.json") == []


def test_load_config_invalid_json(tmp_path):
    path = tmp_path / "mcp.json"
    path.write_text("{oops", encoding="utf-8")
    with pytest.raises(mc.MCPConfigError):
        mc.load_config(path)


def test_load_config_roundtrip(tmp_path):
    path = tmp_path / "mcp.json"
    path.write_text(json.dumps({"servers": {"a": {"command": "x", "enabled": False}}}), encoding="utf-8")
    configs = mc.load_config(path)
    assert configs[0].name == "a"
    assert configs[0].enabled is False


# ---------------------------------------------------------------------------
# Naming
# ---------------------------------------------------------------------------

def test_qualify_and_split_roundtrip():
    assert mc.qualify_tool("fs", "read") == "mcp__fs__read"
    assert mc.split_qualified("mcp__fs__read") == ("fs", "read")
    assert mc.is_mcp_tool("mcp__fs__read") is True


def test_split_qualified_rejects_other_names():
    assert mc.split_qualified("read_file") is None
    assert mc.split_qualified("mcp__fs") is None
    assert mc.split_qualified("mcp____tool") is None
    assert mc.is_mcp_tool("write_file") is False


def test_split_handles_tool_names_with_separator():
    # Server names cannot contain "__", so the first separator is authoritative.
    assert mc.split_qualified("mcp__fs__read__file") == ("fs", "read__file")


# ---------------------------------------------------------------------------
# Result normalisation
# ---------------------------------------------------------------------------

def _text_block(text):
    return SimpleNamespace(type="text", text=text)


def test_result_to_envelope_success():
    result = SimpleNamespace(content=[_text_block("hello"), _text_block("world")], isError=False)
    envelope = mc.result_to_envelope("mcp__s__t", result)
    assert envelope["status"] == "success"
    assert envelope["tool"] == "mcp__s__t"
    assert envelope["result"]["content"] == "hello\nworld"


def test_result_to_envelope_error_sets_error_msg():
    result = SimpleNamespace(content=[_text_block("boom")], isError=True)
    envelope = mc.result_to_envelope("mcp__s__t", result)
    assert envelope["status"] == "error"
    assert envelope["result"]["error_msg"] == "boom"


def test_result_to_envelope_keeps_structured_verbatim():
    result = SimpleNamespace(content=[], structuredContent={"a": 1}, isError=False)
    envelope = mc.result_to_envelope("mcp__s__t", result)
    assert envelope["result"]["structured"] == {"a": 1}


def test_result_to_envelope_does_not_truncate_large_text():
    """MCP results are passed through untruncated by design."""
    big = "x" * 250_000
    result = SimpleNamespace(content=[_text_block(big)], isError=False)
    envelope = mc.result_to_envelope("mcp__s__t", result)
    assert envelope["result"]["content"] == big
    assert "truncated" not in envelope["result"]


def test_result_to_envelope_does_not_truncate_large_structured():
    big = {"blob": "y" * 250_000}
    result = SimpleNamespace(content=[], structuredContent=big, isError=False)
    envelope = mc.result_to_envelope("mcp__s__t", result)
    assert envelope["result"]["structured"] == big
    assert "truncated" not in envelope["result"]


# ---------------------------------------------------------------------------
# Duplicate text/structured payloads (the Stitch case)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "dumps",
    [
        lambda s: json.dumps(s),
        lambda s: json.dumps(s, ensure_ascii=False),
        lambda s: json.dumps(s, indent=2),
        lambda s: json.dumps(s, indent=2, ensure_ascii=False),
    ],
    ids=["compact", "compact-unicode", "indent2", "indent2-unicode"],
)
def test_result_to_envelope_drops_text_duplicate_of_structured(dumps):
    """Servers echo structuredContent as a text block; shipping both doubles size."""
    structured = {"projects": [{"name": "projects/1", "title": "Dashboard"}]}
    result = SimpleNamespace(
        content=[_text_block(dumps(structured))],
        structuredContent=structured,
        isError=False,
    )
    envelope = mc.result_to_envelope("mcp__stitch__list_projects", result)
    assert envelope["result"]["structured"] == structured
    assert "content" not in envelope["result"]


def test_result_to_envelope_drops_reordered_duplicate():
    """The real Stitch case: same data, different key order and separators."""
    structured = {"projects": [{"name": "projects/1", "title": "Dash"}]}
    reordered = '{"projects":[{"title":"Dash","name":"projects/1"}]}'
    result = SimpleNamespace(
        content=[_text_block(reordered)],
        structuredContent=structured,
        isError=False,
    )
    envelope = mc.result_to_envelope("mcp__stitch__list_projects", result)
    assert "content" not in envelope["result"]
    assert envelope["result"]["structured"] == structured


def test_redundant_copy_ignores_non_json_text():
    assert mc._is_redundant_copy("not json at all", {"a": 1}) is False
    assert mc._is_redundant_copy("", {"a": 1}) is False
    assert mc._is_redundant_copy('{"a": 1}', None) is False


def test_duplicate_dropping_halves_the_payload():
    structured = {"projects": [{"designMd": "d" * 5000} for _ in range(8)]}
    duplicated = SimpleNamespace(
        content=[_text_block(json.dumps(structured))],
        structuredContent=structured,
        isError=False,
    )
    deduped = mc.result_to_envelope("mcp__s__t", duplicated)
    both = {"structured": structured, "content": json.dumps(structured)}
    assert len(json.dumps([deduped])) < len(json.dumps([both])) * 0.6


def test_result_to_envelope_keeps_informative_text_beside_structured():
    """A human-readable summary next to JSON is NOT a duplicate; keep it."""
    structured = {"count": 2}
    result = SimpleNamespace(
        content=[_text_block("Found 2 projects")],
        structuredContent=structured,
        isError=False,
    )
    envelope = mc.result_to_envelope("mcp__s__t", result)
    assert envelope["result"]["structured"] == {"count": 2}
    assert envelope["result"]["content"] == "Found 2 projects"


def test_result_to_envelope_keeps_multiple_text_blocks_beside_structured():
    structured = {"count": 1}
    result = SimpleNamespace(
        content=[_text_block("line one"), _text_block("line two")],
        structuredContent=structured,
        isError=False,
    )
    envelope = mc.result_to_envelope("mcp__s__t", result)
    assert envelope["result"]["content"] == "line one\nline two"


def test_result_to_envelope_text_only_unaffected():
    result = SimpleNamespace(content=[_text_block("plain")], isError=False)
    envelope = mc.result_to_envelope("mcp__s__t", result)
    assert envelope["result"]["content"] == "plain"
    assert "structured" not in envelope["result"]


# ---------------------------------------------------------------------------
# Empty results must not read as plain success
# ---------------------------------------------------------------------------

def test_empty_structured_result_is_annotated():
    result = SimpleNamespace(content=[], structuredContent={}, isError=False)
    envelope = mc.result_to_envelope("mcp__stitch__list_screens", result)
    assert envelope["status"] == "success"
    assert "note" in envelope["result"]
    assert "empty result" in envelope["result"]["note"]


def test_fully_empty_result_is_annotated():
    result = SimpleNamespace(content=[], structuredContent=None, isError=False)
    envelope = mc.result_to_envelope("mcp__s__t", result)
    assert "note" in envelope["result"]


def test_non_empty_result_has_no_note():
    result = SimpleNamespace(content=[], structuredContent={"projects": []}, isError=False)
    envelope = mc.result_to_envelope("mcp__s__t", result)
    assert "note" not in envelope["result"]


def test_error_result_has_no_empty_note():
    result = SimpleNamespace(content=[_text_block("boom")], isError=True)
    envelope = mc.result_to_envelope("mcp__s__t", result)
    assert "note" not in envelope["result"]
    assert envelope["result"]["error_msg"] == "boom"


def test_result_to_envelope_renders_images_and_resources():
    image = SimpleNamespace(type="image", mimeType="image/png", data="AAAA")
    resource = SimpleNamespace(type="resource", resource=SimpleNamespace(uri="file://x", text="body"))
    result = SimpleNamespace(content=[image, resource], isError=False)
    content = mc.result_to_envelope("mcp__s__t", result)["result"]["content"]
    assert "image/png" in content
    assert "body" in content


def test_error_envelope_shape():
    envelope = mc.error_envelope("mcp__s__t", "nope", "MCP_X")
    assert envelope == {
        "status": "error",
        "tool": "mcp__s__t",
        "result": {"error_msg": "nope", "error_code": "MCP_X"},
    }


# ---------------------------------------------------------------------------
# Read-only resolution
# ---------------------------------------------------------------------------

def test_resolve_read_only_config_wins_over_annotation():
    config = mc.MCPServerConfig(name="s", transport="stdio", read_only_tools=["listed"])
    annotations = SimpleNamespace(readOnlyHint=False)
    assert mc.resolve_read_only(config, "listed", annotations) is True


def test_resolve_read_only_uses_annotation():
    config = mc.MCPServerConfig(name="s", transport="stdio")
    assert mc.resolve_read_only(config, "x", SimpleNamespace(readOnlyHint=True)) is True
    assert mc.resolve_read_only(config, "x", SimpleNamespace(readOnlyHint=False)) is False
    # Unannotated tools must default to unsafe.
    assert mc.resolve_read_only(config, "x", None) is False


# ---------------------------------------------------------------------------
# Catalog rendering
# ---------------------------------------------------------------------------

def _tool_info(name="mcp__s__t", description="does a thing", schema=None, read_only=False):
    return mc.MCPToolInfo(
        server="s",
        tool="t",
        qualified_name=name,
        description=description,
        input_schema=schema or {"properties": {"path": {"type": "string"}}, "required": ["path"]},
        read_only=read_only,
    )


def test_build_catalog_empty():
    assert mc.build_catalog([]) == ""


def test_build_catalog_renders_args_and_flags():
    catalog = mc.build_catalog([_tool_info(read_only=True)])
    assert "mcp__s__t" in catalog
    assert "path: string" in catalog
    assert "[read-only]" in catalog
    assert "does a thing" in catalog


# ---------------------------------------------------------------------------
# Parameter hints (the Stitch projectId regression)
# ---------------------------------------------------------------------------

def test_catalog_includes_parameter_hint():
    schema = {
        "properties": {
            "projectId": {
                "type": "string",
                "description": "Required. Identifier. The project ID to list screens for, "
                               "example: '123', without the `projects/` prefix.",
            }
        },
        "required": ["projectId"],
    }
    catalog = mc.build_catalog([_tool_info(schema=schema)])
    assert "projectId: string" in catalog
    assert "without the `projects/` prefix" in catalog


def test_catalog_includes_enum_values():
    schema = {
        "properties": {
            "deviceType": {"type": "string", "enum": ["MOBILE", "DESKTOP", "TABLET"]}
        }
    }
    catalog = mc.build_catalog([_tool_info(schema=schema)])
    assert "MOBILE|DESKTOP|TABLET" in catalog


def test_catalog_hint_drops_boilerplate():
    schema = {
        "properties": {
            "name": {"type": "string", "description": "Required. The resource name."}
        }
    }
    catalog = mc.build_catalog([_tool_info(schema=schema)])
    assert "Required." not in catalog
    assert "The resource name" in catalog


def test_catalog_hint_truncates_but_keeps_important_clause():
    long_prefix = "Optional. " + ("blah " * 80)
    schema = {
        "properties": {
            "id": {
                "type": "string",
                "description": long_prefix + "Format: `projects/{project}`",
            }
        }
    }
    catalog = mc.build_catalog([_tool_info(schema=schema)])
    assert "Format: `projects/{project}`" in catalog
    assert len(catalog) < 400


def test_catalog_hint_respects_limit():
    schema = {
        "properties": {"a": {"type": "string", "description": "word " * 200}}
    }
    catalog = mc.build_catalog([_tool_info(schema=schema)])
    assert "..." in catalog


def test_param_hint_handles_empty_and_none():
    assert mc._param_hint(None) == ""
    assert mc._param_hint("") == ""
    assert mc._param_hint("Required.") == ""


def test_build_catalog_marks_optional_args():
    schema = {"properties": {"a": {"type": "string"}, "b": {"type": "integer"}}, "required": ["a"]}
    catalog = mc.build_catalog([_tool_info(schema=schema)])
    assert "a: string" in catalog
    assert "b?: integer" in catalog


def test_build_catalog_respects_budget():
    tools = [_tool_info(name=f"mcp__s__t{i}", description="d" * 100) for i in range(50)]
    catalog = mc.build_catalog(tools, budget=500)
    assert "omitted for brevity" in catalog
    assert len(catalog) < 900


def test_build_catalog_truncates_long_description():
    catalog = mc.build_catalog([_tool_info(description="d" * 500)])
    assert "..." in catalog
    assert len(catalog) < 300


# ---------------------------------------------------------------------------
# Manager behaviour without servers
# ---------------------------------------------------------------------------

def test_manager_call_unknown_name_returns_error():
    manager = mc.MCPManager()
    envelope = manager.call_tool("read_file", {})
    assert envelope["status"] == "error"
    assert envelope["result"]["error_code"] == "MCP_BAD_NAME"


def test_manager_call_without_connection_returns_error():
    manager = mc.MCPManager()
    envelope = manager.call_tool("mcp__ghost__tool", {})
    assert envelope["status"] == "error"
    assert envelope["result"]["error_code"] == "MCP_SERVER_DOWN"


def test_manager_start_without_config_is_noop(tmp_path):
    manager = mc.MCPManager(tmp_path / "missing.json")
    assert manager.start() is False
    assert manager.started is False
    assert manager.list_tools() == {}
    manager.stop()  # must not raise


def test_manager_start_reports_config_error(tmp_path):
    path = tmp_path / "mcp.json"
    path.write_text("{bad", encoding="utf-8")
    manager = mc.MCPManager(path)
    assert manager.start() is False
    assert "<config>" in manager.status()["errors"]


def test_manager_disabled_servers_are_skipped(tmp_path):
    path = tmp_path / "mcp.json"
    path.write_text(
        json.dumps({"servers": {"a": {"command": "definitely-not-real", "enabled": False}}}),
        encoding="utf-8",
    )
    manager = mc.MCPManager(path)
    assert manager.start() is False
    manager.stop()


def test_manager_catalog_and_status(tmp_path):
    manager = mc.MCPManager(tmp_path / "missing.json")
    manager._tools["mcp__s__t"] = _tool_info()
    assert "mcp__s__t" in manager.catalog()
    assert manager.get_tool("mcp__s__t").server == "s"
    assert manager.server_for("mcp__s__t") == "s"
    assert manager.is_read_only("mcp__s__t") is False
    status = manager.status()
    assert status["tools"] == 1
    assert status["started"] is False


def test_module_level_dispatch_reports_not_started(monkeypatch):
    manager = mc.MCPManager()
    monkeypatch.setattr(mc, "_manager", manager)
    envelope = mc.call_mcp_tool("mcp__s__t", {})
    assert envelope["status"] == "error"
    assert envelope["result"]["error_code"] == "MCP_NOT_STARTED"
