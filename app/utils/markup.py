"""Rich-markup helpers shared across the UI layer."""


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
