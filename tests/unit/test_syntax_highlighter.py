"""Unit tests for the Pygments-based code highlighter."""

from __future__ import annotations

from pygments.lexers import PythonLexer, TextLexer

from app.utils.syntax_highlighter import SyntaxHighlighter


def test_get_lexer_by_filename_and_fallback():
    assert isinstance(SyntaxHighlighter.get_lexer("example.py"), PythonLexer)
    assert isinstance(SyntaxHighlighter.get_lexer("no-extension"), TextLexer)


def test_colorize_line_keeps_text_and_applies_styles():
    lexer = PythonLexer()
    line = SyntaxHighlighter.colorize_line("x = 1\n", lexer)

    assert line.plain == "x = 1\n"
    assert line.spans
    assert any(span.style for span in line.spans)


def test_highlight_code_groups_multiline_code_per_line():
    code = "def f():\n    return 1\n"
    lines = SyntaxHighlighter.highlight_code(code, "example.py")

    assert [line.plain for line in lines] == ["def f():", "    return 1"]
    assert any(span.style for line in lines for span in line.spans)


def test_highlight_code_preserves_multiline_strings():
    code = '"""first\nsecond"""\nx = 1\n'
    lines = SyntaxHighlighter.highlight_code(code, "example.py")

    assert [line.plain for line in lines] == ['"""first', 'second"""', "x = 1"]


def test_highlight_code_empty_input():
    lines = SyntaxHighlighter.highlight_code("", "example.py")
    assert all(line.plain == "" for line in lines)
