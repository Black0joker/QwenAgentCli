"""Unit tests for the slash-command registry."""

from __future__ import annotations

import pytest

from app.command_defs import AVAILABLE_MODELS, COMMANDS, Command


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
