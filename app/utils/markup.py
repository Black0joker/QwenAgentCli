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
_TAG_NAME = rf"(?:bold(?:\s+{_STYLEABLE})?|dim|italic|{_STYLEABLE})"
_OPENER_RE = re.compile(rf"{_TAG_NAME}")
_CLOSER_RE = re.compile(rf"/(?:{_TAG_NAME})?")
# An escaped tag candidate: one backslash (not itself escaped) + "[...]".
# After safe_escape, intentional tags carry exactly one backslash while
# model-typed literals carry three or more, so this also preserves the
# old parity behavior for intentionally escaped brackets.
_RESTORE_RE = re.compile(r"(?<!\\)\\(\[[^\[\]]*\])")


def render_model_markup(text: str) -> str:
    """Escape *text* but restore an allowlist of styling tags.

    The model writes its final answer with a small set of Rich markup tags
    (headings, code spans, dim asides). This escapes everything first via
    :func:`safe_escape`, then re-enables only ``bold``/``dim``/``italic``,
    ``green``/``yellow``/``cyan``, ``bold <style>`` combos, hex colors, and
    their closers. The ``(?<!\\\\)`` guard keeps intentionally escaped
    brackets (``\\\\[`` in the source) literal.

    Closer restoration is balance-aware: a bare ``[/]`` is restored only
    while an opener is pending, and a named closer only on an exact match
    with the innermost opener. Anything else (stray ``[/]``, closers for
    non-allowlisted openers such as ``[red]x[/]``, literal ``[/...]`` inside
    streamed file content) stays escaped and renders literally. The output
    therefore always parses cleanly under both ``rich.markup`` and
    ``textual.markup`` (which raise *different* ``MarkupError`` classes),
    so it can be embedded in the outer finish-style wrapper safely.
    """
    escaped = safe_escape(text)
    out = []
    stack = []
    pos = 0
    for match in _RESTORE_RE.finditer(escaped):
        out.append(escaped[pos:match.start()])
        tag = match.group(1)
        name = tag[1:-1]
        if name.startswith("/"):
            if (
                _CLOSER_RE.fullmatch(name)
                and stack
                and (name[1:] == "" or name[1:] == stack[-1])
            ):
                stack.pop()
                out.append(tag)
            else:
                out.append("\\" + tag)
        elif _OPENER_RE.fullmatch(name):
            stack.append(name)
            out.append(tag)
        else:
            out.append("\\" + tag)
        pos = match.end()
    out.append(escaped[pos:])
    return "".join(out)
