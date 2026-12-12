"""Unit tests for the slash-command registry."""

from __future__ import annotations

import pytest

from app.command_defs import AVAILABLE_MODELS, COMMANDS, Command, next_fallback_model


def test_every_command_name_starts_with_slash():
    assert all(cmd.name.startswith("/") for cmd in COMMANDS)


def test_command_names_are_unique():
    names = [cmd.name for cmd in COMMANDS]
    assert len(names) == len(set(names))


def test_command_descriptions_are_non_empty():
    assert all(cmd.description.strip() for cmd in COMMANDS)


def test_expected_core_commands_are_registered():
    names = {cmd.name for cmd in COMMANDS}
    for required in (
        "/clear",
        "/help",
        "/new",
        "/settings",
        "/model",
        "/quit",
        "/chats",
        "/change_chat",
        "/mode",
        "/reasoning",
        "/remove_chat",
        "/remove_chats",
        "/plan",
        "/attach",
        "/init",
    ):
        assert required in names


def test_command_requires_argument_flags():
    by_name = {cmd.name: cmd for cmd in COMMANDS}
    assert by_name["/change_chat"].requires_arguments is True
    assert by_name["/clear"].requires_arguments is False


def test_command_rejects_names_without_slash():
    with pytest.raises(ValueError, match="must start with"):
        Command("help", "desc")


def test_available_models_is_non_empty_and_unique():
    assert AVAILABLE_MODELS
    assert len(AVAILABLE_MODELS) == len(set(AVAILABLE_MODELS))


def test_next_fallback_model_walks_the_whole_chain():
    expected = ["qwen3.8-max", "qwen3.7-max", "qwen3.7-plus", None]
    actual = []
    current = AVAILABLE_MODELS[0]
    for _ in range(len(AVAILABLE_MODELS)):
        current = next_fallback_model(current)
        actual.append(current)
    assert actual == expected


def test_next_fallback_model_stops_at_the_lowest_model():
    assert next_fallback_model(AVAILABLE_MODELS[-1]) is None


def test_next_fallback_model_unknown_model_starts_at_the_top():
    assert next_fallback_model("some-retired-model") == AVAILABLE_MODELS[0]
