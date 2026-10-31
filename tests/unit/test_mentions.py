"""Unit tests for @-mention extraction and prompt augmentation."""

from __future__ import annotations

import json
import os

from app.utils import mentions


def test_extract_bare_and_quoted_mentions():
    text = '@main.py and @"dir/my file.py" and @app/agent/module.py'
    assert mentions.extract_mentioned_paths(text) == [
        "main.py",
        "dir/my file.py",
        "app/agent/module.py",
    ]


def test_extract_ignores_emails_and_dedupes():
    assert mentions.extract_mentioned_paths("foo@bar.com") == []
    assert mentions.extract_mentioned_paths("@a.py @a.py") == ["a.py"]


def test_extract_strips_trailing_punctuation():
    assert mentions.extract_mentioned_paths("@a.py, then @b.py.") == ["a.py", "b.py"]


def test_extract_empty_mention_is_ignored():
    assert mentions.extract_mentioned_paths("@") == []


def test_read_mentioned_files_reads_files_and_directories(workspace):
    (workspace / "hello.txt").write_text("hello world", encoding="utf-8")
    sub = workspace / "sub"
    sub.mkdir()
    (sub / "a.py").write_text("print(1)\n", encoding="utf-8")
    (sub / ".hidden").write_text("secret", encoding="utf-8")
    (sub / "__pycache__").mkdir()

    files, warnings = mentions.read_mentioned_files(["hello.txt", "sub"], str(workspace))
    assert warnings == []
    assert len(files) == 2
    assert files[0]["tool"] == "read_file"
    assert files[0]["result"]["content"] == "hello world"
    assert files[1]["tool"] == "list_directory"
    # Directory entries are workspace-relative, not relative to the listed dir.
    assert files[1]["result"]["entries"] == [os.path.join("sub", "a.py")]


def test_read_mentioned_files_blocks_escape(workspace):
    files, warnings = mentions.read_mentioned_files(["../outside.txt"], str(workspace))
    assert files == []
    assert "outside workspace" in warnings[0]


def test_read_mentioned_files_reports_missing(workspace):
    files, warnings = mentions.read_mentioned_files(["missing.txt"], str(workspace))
    assert files == []
    assert "missing.txt" in warnings[0]


def test_read_mentioned_files_caps_total_chars(workspace, monkeypatch):
    (workspace / "big.txt").write_text("x" * 100, encoding="utf-8")
    monkeypatch.setattr(mentions, "MAX_TOTAL_CHARS", 10)
    files, warnings = mentions.read_mentioned_files(["big.txt"], str(workspace))
    assert files == []
    assert "total size limit" in warnings[0]


def test_build_augmented_prompt_includes_envelope(workspace):
    (workspace / "a.txt").write_text("alpha", encoding="utf-8")
    result = mentions.build_augmented_prompt("@a.txt explain", str(workspace))
    assert result["prompt"].startswith("Read files :")
    assert result["prompt"].endswith("a.txt explain")
    assert result["attached"] == ["a.txt"]
    assert result["warnings"] == []
    assert result["cleaned"] == "a.txt explain"
    # The embedded JSON is a list of tool result envelopes.
    start = result["prompt"].index("[")
    end = result["prompt"].index("]", start) + 1
    payload = json.loads(result["prompt"][start:end])
    assert payload[0]["tool"] == "read_file"


def test_build_augmented_prompt_without_mentions_returns_text():
    result = mentions.build_augmented_prompt("plain prompt", ".")
    assert result["prompt"] == "plain prompt"
    assert result["attached"] == []
    assert result["files"] == []


def test_build_augmented_prompt_returns_original_when_unreadable(workspace):
    result = mentions.build_augmented_prompt("@missing.txt hi", str(workspace))
    assert result["prompt"] == "@missing.txt hi"
    assert result["attached"] == []
    assert result["warnings"]
