"""Rich-markup helpers shared across the UI layer."""

import re


def safe_escape(text: str) -> str:
    """Escape *text* so it can be safely embedded inside Rich markup.

    Rich's built-in ``escape()`` only replaces ``[`` with ``\\[`` but does
    **not** escape backslashes.  If the source text already contains ``\\[``
    the result becomes ``\\\\[`` which Rich reads as a literal backslash
    followed by an *unescaped* ``[``, re-opening markup interpretation and
    potentially producing ``MarkupError`` (unbalanced / mismatched tags).

    This helper escapes backslashes **first**, then brackets, so the output
    is always safe to interpolate into a Rich markup string.
    """
    return text.replace("\\", "\\\\").replace("[", "\\[")


# Tags the model may use when styling its answers (see the system prompts'
# response-styling rules). Everything else stays escaped: no links/clicks,
# no event/style tags — colors are cosmetic-only and cannot inject behavior.
_STYLEABLE_NAMES = r"bold|dim|italic|green|yellow|cyan"
_HEX = r"#[0-9a-fA-F]{6}"
_STYLEABLE = rf"(?:{_STYLEABLE_NAMES}|{_HEX})"
_OPENER_RE = re.compile(rf"(?<!\\)\\\[(bold(?:\s+{_STYLEABLE})?|dim|italic|{_STYLEABLE})\]")
_CLOSER_RE = re.compile(rf"(?<!\\)\\\[/((?:bold(?:\s+{_STYLEABLE})?|dim|italic|{_STYLEABLE})?)\]")


def render_model_markup(text: str) -> str:
    """Escape *text* but restore an allowlist of styling tags.

    The model writes its final answer with a small set of Rich markup tags
    (headings, code spans, dim asides). This escapes everything first via
    :func:`safe_escape`, then re-enables only ``bold``/``dim``/``italic``,
    ``green``/``yellow``/``cyan``, ``bold <style>`` combos, hex colors, and
    their closers. The ``(?<!\\\\)`` guard keeps intentionally escaped
    brackets (``\\\\[`` in the source) literal.
    """
    escaped = safe_escape(text)
    escaped = _OPENER_RE.sub(r"[\1]", escaped)
    escaped = _CLOSER_RE.sub(r"[/\1]", escaped)
    return escaped
