"""Unit tests for the safety-first edit_file engine."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.agent import edit_file as ef


def _write(path: Path, text: str, newline: str | None = None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline=newline) as f:
        f.write(text)
    return path


def test_exact_replace_success(tmp_path):
    path = _write(tmp_path / "a.py", "def f():\n    return 1\n")
    result = ef.edit_file(str(path), "    return 1", "    return 2")
    assert result.success is True
    assert result.edit_applied is True
    assert result.match_type == "exact"
    assert result.confidence == 1.0
    assert path.read_text(encoding="utf-8") == "def f():\n    return 2\n"


def test_dry_run_does_not_write(tmp_path):
    path = _write(tmp_path / "a.py", "hello\n")
    result = ef.edit_file(str(path), "hello", "bye", dry_run=True)
    assert result.success is True
    assert result.edit_applied is False
    assert path.read_text(encoding="utf-8") == "hello\n"


def test_missing_file(tmp_path):
    result = ef.edit_file(str(tmp_path / "missing.py"), "a", "b")
    assert result.success is False
    assert result.error == "file_not_found"


def test_empty_search_and_missing_replace(tmp_path):
    path = _write(tmp_path / "a.py", "x\n")
    assert ef.edit_file(str(path), "", "y").error == "empty_search"
    assert ef.edit_file(str(path), "x", None).error == "missing_replace"


def test_invalid_operation(tmp_path):
    path = _write(tmp_path / "a.py", "x\n")
    result = ef.edit_file(str(path), "x", "y", operation="insert")
    assert result.success is False
    assert result.error == "invalid_operation"


def test_file_too_large(tmp_path):
    path = _write(tmp_path / "a.py", "x" * 100)
    result = ef.edit_file(str(path), "x", "y", max_file_size=10)
    assert result.success is False
    assert result.error == "file_too_large"


def test_no_match(tmp_path):
    path = _write(tmp_path / "a.py", "hello world\n")
    result = ef.edit_file(str(path), "not present", "x")
    assert result.success is False
    assert result.error == "no_match"


def test_ambiguous_match(tmp_path):
    path = _write(tmp_path / "a.py", "same\nsame\n")
    result = ef.edit_file(str(path), "same", "different")
    assert result.success is False
    assert result.error == "ambiguous_match"
    assert result.match_count == 2
    assert len(result.candidates) == 2


def test_context_disambiguates_match(tmp_path):
    path = _write(tmp_path / "a.py", "first\nsame\nsecond\nsame\n")
    result = ef.edit_file(
        str(path),
        "same",
        "changed",
        context_before="first",
        context_after="second",
    )
    assert result.success is True
    assert path.read_text(encoding="utf-8") == "first\nchanged\nsecond\nsame\n"


def test_preserves_crlf_line_endings(tmp_path):
    path = _write(tmp_path / "a.py", "line1\r\nline2\r\n", newline="")
    result = ef.edit_file(str(path), "line2", "changed")
    assert result.success is True
    raw = path.read_bytes()
    assert b"\r\n" in raw
    assert b"line1\r\nchanged\r\n" in raw


def test_crlf_file_matches_lf_search_and_preserves_crlf(tmp_path):
    path = _write(tmp_path / "a.py", "a\r\nb\r\nc\r\n", newline="")
    result = ef.edit_file(str(path), "a\nb", "a\nB")
    assert result.success is True
    # The engine normalizes line endings before matching, so this is an
    # exact match against the normalized content.
    assert result.match_type == "exact"
    assert "a\r\nB\r\n" in path.read_text(encoding="utf-8", newline="")


def test_indentation_normalized_match(tmp_path):
    path = _write(tmp_path / "a.py", "def f():\n    x = 1\n    return x\n")
    # The snippet uses two-space indentation; the file uses four. The engine
    # matches after normalization and re-indents the replacement to four.
    result = ef.edit_file(str(path), "  x = 1\n  return x", "  x = 2\n  return x")
    assert result.success is True
    assert result.match_type in ("indentation_normalized", "whitespace_normalized")
    assert path.read_text(encoding="utf-8") == "def f():\n    x = 2\n    return x\n"


def test_fuzzy_candidate_is_never_auto_applied(tmp_path):
    path = _write(tmp_path / "a.py", "def calculate_total(items):\n    return sum(items)\n")
    original = path.read_text(encoding="utf-8")
    # One character differs: should become a candidate, not an edit.
    result = ef.edit_file(str(path), "def calculate_totl(items):\n    return sum(items)", "x")
    assert result.success is False
    assert result.error in ("no_match", "unsafe_match")
    assert path.read_text(encoding="utf-8") == original
    if result.error == "unsafe_match":
        assert result.candidates


def test_symbol_scope_missing(tmp_path):
    path = _write(tmp_path / "a.py", "def f():\n    pass\n")
    result = ef.edit_file(str(path), "pass", "return 1", symbol="Missing.method")
    assert result.success is False
    assert result.error == "symbol_not_found"


def test_replace_code_returns_dict(tmp_path):
    path = _write(tmp_path / "a.py", "value = 1\n")
    result = ef.replace_code(str(path), "value = 1", "value = 2")
    assert result["success"] is True
    assert result["edit_applied"] is True
    assert path.read_text(encoding="utf-8") == "value = 2\n"


def test_validator_failure_prevents_write(tmp_path):
    class RejectAll:
        def validate(self, file_path, content):
            return ef.ValidationResult(False, "reject", "nope")

    path = _write(tmp_path / "a.py", "x = 1\n")
    result = ef.edit_file(str(path), "x = 1", "x = 2", validators=[RejectAll()])
    assert result.success is False
    assert result.error == "validation_failed"
    assert path.read_text(encoding="utf-8") == "x = 1\n"


def test_validator_success_allows_write(tmp_path):
    class AcceptAll:
        def validate(self, file_path, content):
            return ef.ValidationResult(True, "accept")

    path = _write(tmp_path / "a.py", "x = 1\n")
    result = ef.edit_file(str(path), "x = 1", "x = 2", validators=[AcceptAll()])
    assert result.success is True
    assert result.validation["syntax"] == "passed"
    assert path.read_text(encoding="utf-8") == "x = 2\n"


def test_edit_result_to_dict_omits_empty_fields(tmp_path):
    path = _write(tmp_path / "a.py", "x\n")
    result = ef.edit_file(str(path), "x", "y")
    payload = result.to_dict()
    assert payload["success"] is True
    assert payload["match_type"] == "exact"
    assert "error" not in payload
    assert payload["edit_applied"] is True
