"""Tests for MCP-aware system prompt composition and deferred refresh."""

from __future__ import annotations

import pytest

from app.agent import module
from app import agent_wrapper as aw


CATALOG = "- mcp__fs__read {path: string} - read a file [read-only]"


class FakeManager:
    def __init__(self, catalog=CATALOG, started=True):
        self._catalog = catalog
        self.started = started

    def catalog(self, budget=None):
        return self._catalog


class FakeClient:
    """Records system prompt uploads."""

    def __init__(self):
        self.prompts = []
        self.settings_calls = 0
        self.fail = False

    def update_system_prompt(self, instruction):
        if self.fail:
            raise RuntimeError("network down")
        self.prompts.append(instruction)
        return {"success": True}

    def update_settings(self):
        self.settings_calls += 1
        return {"success": True}


def make_wrapper(monkeypatch, catalog=CATALOG, started=True):
    app = aw.AgentWrapper.__new__(aw.AgentWrapper)
    aw.AgentWrapper.__init__(app, None)
    app.client = FakeClient()
    app.system_prompt_choice = "1"
    fake = lambda: FakeManager(catalog, started)  # noqa: E731
    # compose_system_prompt/mcp_prompt_signature resolve through mcp_client,
    # while the permission helpers use agent_wrapper's own import.
    monkeypatch.setattr("app.agent.mcp_client.get_mcp_manager", fake)
    monkeypatch.setattr(aw, "get_mcp_manager", fake)
    return app


# ---------------------------------------------------------------------------
# compose_system_prompt
# ---------------------------------------------------------------------------

def test_compose_without_mcp_returns_base_prompt(monkeypatch):
    monkeypatch.setattr(
        "app.agent.mcp_client.get_mcp_manager", lambda: FakeManager("", False)
    )
    assert module.compose_system_prompt("1") == module.load_system_prompt_by_choice("1")


def test_compose_appends_mcp_section(monkeypatch):
    monkeypatch.setattr(
        "app.agent.mcp_client.get_mcp_manager", lambda: FakeManager()
    )
    prompt = module.compose_system_prompt("1")
    base = module.load_system_prompt_by_choice("1")
    assert prompt.startswith(base.rstrip())
    assert module.MCP_SYSTEM_PROMPT_HEADER in prompt
    assert "mcp__fs__read" in prompt
    # The base persona must still be intact above the section.
    assert len(prompt) > len(base)


def test_compose_is_deterministic(monkeypatch):
    monkeypatch.setattr(
        "app.agent.mcp_client.get_mcp_manager", lambda: FakeManager()
    )
    assert module.compose_system_prompt("1") == module.compose_system_prompt("1")


def test_compose_survives_manager_failure(monkeypatch):
    def boom():
        raise RuntimeError("manager exploded")

    monkeypatch.setattr("app.agent.mcp_client.get_mcp_manager", boom)
    assert module.compose_system_prompt("1") == module.load_system_prompt_by_choice("1")


def test_compose_accepts_explicit_catalog(monkeypatch):
    monkeypatch.setattr(
        "app.agent.mcp_client.get_mcp_manager", lambda: FakeManager("", False)
    )
    prompt = module.compose_system_prompt("1", catalog=CATALOG)
    assert "mcp__fs__read" in prompt


# ---------------------------------------------------------------------------
# mcp_prompt_signature
# ---------------------------------------------------------------------------

def test_signature_empty_without_mcp(monkeypatch):
    monkeypatch.setattr(
        "app.agent.mcp_client.get_mcp_manager", lambda: FakeManager("", False)
    )
    assert module.mcp_prompt_signature() == ""


def test_signature_changes_with_tool_set(monkeypatch):
    monkeypatch.setattr(
        "app.agent.mcp_client.get_mcp_manager", lambda: FakeManager(CATALOG)
    )
    first = module.mcp_prompt_signature()
    monkeypatch.setattr(
        "app.agent.mcp_client.get_mcp_manager",
        lambda: FakeManager(CATALOG + "\n- mcp__fs__write"),
    )
    second = module.mcp_prompt_signature()
    assert first and second and first != second


def test_signature_stable_for_same_tool_set(monkeypatch):
    monkeypatch.setattr(
        "app.agent.mcp_client.get_mcp_manager", lambda: FakeManager(CATALOG)
    )
    assert module.mcp_prompt_signature() == module.mcp_prompt_signature()


# ---------------------------------------------------------------------------
# refresh_system_prompt / deferral
# ---------------------------------------------------------------------------

def test_refresh_uploads_when_signature_changes(monkeypatch):
    wrapper = make_wrapper(monkeypatch)
    outcome = wrapper.refresh_system_prompt()
    assert outcome["applied"] is True
    assert outcome["reason"] == "updated"
    assert len(wrapper.client.prompts) == 1
    assert "mcp__fs__read" in wrapper.client.prompts[0]
    assert wrapper.client.settings_calls == 1


def test_refresh_is_skipped_when_unchanged(monkeypatch):
    wrapper = make_wrapper(monkeypatch)
    wrapper.refresh_system_prompt()
    wrapper.client.prompts.clear()

    outcome = wrapper.refresh_system_prompt()
    assert outcome["applied"] is False
    assert outcome["reason"] == "unchanged"
    assert wrapper.client.prompts == []


def test_refresh_is_deferred_while_running(monkeypatch):
    wrapper = make_wrapper(monkeypatch)
    wrapper.running = True

    outcome = wrapper.refresh_system_prompt()
    assert outcome["applied"] is False
    assert outcome["reason"] == "deferred"
    assert wrapper.client.prompts == []
    assert wrapper._pending_system_prompt_refresh is True

    # Signature must NOT be recorded yet, or the flush would be skipped.
    assert wrapper.system_prompt_mcp_signature == ""


def test_deferred_refresh_flushes_after_run(monkeypatch):
    wrapper = make_wrapper(monkeypatch)
    wrapper.running = True
    wrapper.refresh_system_prompt()

    wrapper.running = False
    outcome = wrapper.flush_pending_system_prompt_refresh()
    assert outcome["applied"] is True
    assert len(wrapper.client.prompts) == 1
    assert wrapper._pending_system_prompt_refresh is False
    assert wrapper.system_prompt_mcp_signature != ""


def test_flush_without_pending_is_noop(monkeypatch):
    wrapper = make_wrapper(monkeypatch)
    outcome = wrapper.flush_pending_system_prompt_refresh()
    assert outcome["applied"] is False
    assert wrapper.client.prompts == []


def test_flush_twice_uploads_once(monkeypatch):
    wrapper = make_wrapper(monkeypatch)
    wrapper.running = True
    wrapper.refresh_system_prompt()
    wrapper.running = False

    wrapper.flush_pending_system_prompt_refresh()
    wrapper.flush_pending_system_prompt_refresh()
    assert len(wrapper.client.prompts) == 1


def test_refresh_error_does_not_raise(monkeypatch):
    wrapper = make_wrapper(monkeypatch)
    wrapper.client.fail = True
    outcome = wrapper.refresh_system_prompt()
    assert outcome["applied"] is False
    assert outcome["reason"] == "error"
    assert wrapper.system_prompt_mcp_signature == ""


def test_refresh_after_failure_can_retry(monkeypatch):
    wrapper = make_wrapper(monkeypatch)
    wrapper.client.fail = True
    assert wrapper.refresh_system_prompt()["applied"] is False

    wrapper.client.fail = False
    outcome = wrapper.refresh_system_prompt()
    assert outcome["applied"] is True
    assert len(wrapper.client.prompts) == 1


def test_prompt_has_no_per_turn_mcp_injection(monkeypatch):
    """The catalog must live in the system prompt, not in every message."""
    assert not hasattr(aw.AgentWrapper, "_inject_mcp_catalog")


def test_removing_servers_shrinks_the_prompt(monkeypatch):
    wrapper = make_wrapper(monkeypatch)
    wrapper.refresh_system_prompt()
    with_mcp = wrapper.client.prompts[-1]

    monkeypatch.setattr(aw, "get_mcp_manager", lambda: FakeManager("", False))
    monkeypatch.setattr(
        "app.agent.mcp_client.get_mcp_manager", lambda: FakeManager("", False)
    )
    wrapper.refresh_system_prompt()
    without = wrapper.client.prompts[-1]

    assert module.MCP_SYSTEM_PROMPT_HEADER in with_mcp
    assert module.MCP_SYSTEM_PROMPT_HEADER not in without
    assert len(without) < len(with_mcp)
