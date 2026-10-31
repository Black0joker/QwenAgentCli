"""Unit tests for the bundled jsonrepair port."""

from __future__ import annotations

import json

import pytest

from app.agent.jsonrepair import JSONRepairError, jsonrepair


def test_valid_json_is_unchanged():
    source = '{"a": 1, "b": [true, null, "x"]}'
    assert json.loads(jsonrepair(source)) == {"a": 1, "b": [True, None, "x"]}


def test_trailing_comma_is_removed():
    assert json.loads(jsonrepair('{"a": 1,}')) == {"a": 1}
    assert json.loads(jsonrepair("[1, 2, 3,]")) == [1, 2, 3]


def test_single_quotes_and_unquoted_keys():
    assert json.loads(jsonrepair("{'a': 'b'}")) == {"a": "b"}
    assert json.loads(jsonrepair("{a: 1, b: 2}")) == {"a": 1, "b": 2}


def test_fenced_json_block():
    repaired = jsonrepair('```json\n{"a": 1}\n```')
    assert json.loads(repaired) == {"a": 1}


def test_python_literals():
    assert json.loads(jsonrepair('{"a": True, "b": False, "c": None}')) == {
        "a": True,
        "b": False,
        "c": None,
    }


def test_repairs_truncated_object():
    repaired = jsonrepair('{"a": 1, "b": [2, 3')
    assert json.loads(repaired) == {"a": 1, "b": [2, 3]}


def test_repairs_unescaped_newline_in_string():
    repaired = jsonrepair('{"a": "line1\nline2"}')
    assert json.loads(repaired)["a"] == "line1\nline2"


def test_jsonrepair_error_has_position():
    with pytest.raises(JSONRepairError) as excinfo:
        jsonrepair("}")
    assert isinstance(excinfo.value.position, int)
    assert "position" in str(excinfo.value)
