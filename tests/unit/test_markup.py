"""Unit tests for the Rich-markup allowlist."""

from __future__ import annotations

import pytest
from rich.markup import render as rich_render
from textual.content import Content


from app.utils.markup import render_model_markup, safe_escape


def test_safe_escape_escapes_backslashes_before_brackets():
    assert safe_escape("a[b]") == r"a\[b]"
    assert safe_escape(r"a\[b]") == r"a\\\[b]"


def test_allowlisted_tags_survive():
    for source in (
        "[bold]hi[/bold]",
        "[dim]x[/dim]",
        "[italic]x[/italic]",
        "[green]x[/green]",
        "[yellow]x[/yellow]",
        "[cyan]x[/cyan]",
        "[bold #58a6ff]x[/]",
        "[bold][cyan]x[/cyan][/bold]",
    ):
        assert render_model_markup(source) == source


def test_disallowed_tags_are_escaped():
    assert render_model_markup("[red]x[/red]") == r"\[red]x\[/red]"
    assert render_model_markup("[link=http://x]x[/link]") == r"\[link=http://x]x\[/link]"
    assert render_model_markup("[on click=evil]x[/]") == r"\[on click=evil]x\[/]"


def test_literal_brackets_are_escaped():
    assert render_model_markup("a [ b") == r"a \[ b"


def test_stray_closers_stay_escaped():
    assert render_model_markup("[/bold]") == r"\[/bold]"
    assert render_model_markup("[/]") == r"\[/]"


def test_unbalanced_opener_is_preserved_without_crashing():
    # The opener is allowlisted, so it is restored; Rich tolerates the
    # missing closer at render time. The key guarantee is no exception.
    result = render_model_markup("[bold]x")
    assert result == "[bold]x"
    rich_render(result)


def test_output_always_parses_as_rich_and_textual_markup():
    samples = [
        "[bold]ok[/bold]",
        "[red]bad[/red]",
        "unbalanced [ and ]",
        r"literal \[bold]not a tag",
        "[bold][cyan]x[/cyan][/bold]",
        "[bold #ff0000]hex[/]",
        "[/]",
        "[link=x]y[/link]",
    ]
    for sample in samples:
        rendered = render_model_markup(sample)
        rich_render(rendered)
        Content.from_markup(rendered)


def test_model_text_cannot_inject_click_actions():
    rendered = render_model_markup("[@click=app.quit]click me[/]")
    assert "\\[@click=app.quit]" in rendered
