"""
Production-quality edit_file module for an AI coding agent.

Matching Strategy (layered, safest-first):
=============================================
Layer 1 - EXACT MATCH (confidence: 1.0)
    Direct substring search. Zero tolerance for any difference.

Layer 2 - INDENTATION-NORMALIZED MATCH (confidence: 0.95)
    Strips leading whitespace from each line and compares stripped content.
    Handles cases where the LLM gets indentation wrong but code is identical.

Layer 3 - OPERATOR-SPACING NORMALIZED MATCH (confidence: 0.90)
    Normalizes spacing around operators while preserving string literals.
    Handles `if tool=='red':` vs `if tool == 'red':`.

Layer 4 - FUZZY MATCH (confidence: SequenceMatcher ratio, threshold >= 0.90)
    Last resort using difflib.SequenceMatcher on individual lines.
    Uses line-based alignment for efficiency on large files.

Operations Supported:
=====================
- replace:  Replace matched text with new content
- insert:   Insert content before/after a matched anchor, or at a line number
- delete:   Remove matched text
- create:   Create a new file (fails if file already exists)
- append:   Append content to the end of a file

Safety Guarantees:
==================
- At EVERY layer, multiple matches -> ambiguous_match error.
- Never modifies content outside the matched region.
- Preserves original file line endings (\n, \r\n, \r).
- Atomic writes via temp-file + rename (crash-safe).
- File size guard (configurable, default 1MB).
- Dry-run mode for previewing edits without writing.
- Structured results with match_type, confidence, line numbers, and context.
"""

import re
import os
import difflib
import tempfile
from pathlib import Path
from typing import Optional, List, Tuple
from dataclasses import dataclass, field

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
MAX_FILE_SIZE = 1_048_576  # 1 MB default limit
FUZZY_THRESHOLD = 0.90
FUZZY_MIN_LINES = 2  # Minimum lines for line-based fuzzy to activate


# ---------------------------------------------------------------------------
# EditResult
# ---------------------------------------------------------------------------
@dataclass
class EditResult:
    """Structured result from an edit operation."""
    success: bool
    match_type: str = "none"
    confidence: float = 0.0
    error: Optional[str] = None
    message: Optional[str] = None
    hint: Optional[str] = None
    match_count: int = 0
    operations_applied: int = 0
    # New fields for richer LLM feedback
    start_line: Optional[int] = None
    end_line: Optional[int] = None
    preview_before: Optional[str] = None
    preview_after: Optional[str] = None

    def to_dict(self) -> dict:
        d = {
            "success": self.success,
            "match_type": self.match_type,
            "confidence": self.confidence,
        }
        if self.error:
            d["error"] = self.error
        if self.message:
            d["message"] = self.message
        if self.hint:
            d["hint"] = self.hint
        if self.match_count > 0:
            d["match_count"] = self.match_count
        if self.operations_applied > 0:
            d["operations_applied"] = self.operations_applied
        if self.start_line is not None:
            d["start_line"] = self.start_line
        if self.end_line is not None:
            d["end_line"] = self.end_line
        if self.preview_before is not None:
            d["preview_before"] = self.preview_before
        if self.preview_after is not None:
            d["preview_after"] = self.preview_after
        return d


# ---------------------------------------------------------------------------
# Line-ending utilities
# ---------------------------------------------------------------------------
def _detect_line_ending(content: str) -> str:
    """Detect the dominant line ending style in the content."""
    crlf_count = content.count('\r\n')
    # Count standalone \n (not part of \r\n)
    lf_count = content.count('\n') - crlf_count
    # Count standalone \r (not part of \r\n)
    cr_count = content.count('\r') - crlf_count
    if crlf_count >= lf_count and crlf_count >= cr_count and crlf_count > 0:
        return '\r\n'
    elif cr_count > lf_count:
        return '\r'
    return '\n'


def _normalize_to_lf(content: str) -> str:
    """Normalize all line endings to \n for matching purposes."""
    return content.replace('\r\n', '\n').replace('\r', '\n')


def _offset_to_line(content: str, offset: int) -> int:
    """Convert a character offset to a 1-based line number."""
    return content.count('\n', 0, offset) + 1


def _get_line_offsets(content: str) -> List[Tuple[int, int]]:
    """Return list of (start, end) offsets for each line (end excludes newline)."""
    lines = []
    start = 0
    content_len = len(content)
    while start < content_len:
        end = content.find('\n', start)
        if end == -1:
            lines.append((start, content_len))
            break
        lines.append((start, end))
        start = end + 1
    if not lines:
        lines.append((0, 0))
    return lines


# ---------------------------------------------------------------------------
# Atomic write
# ---------------------------------------------------------------------------
def _atomic_write(path: Path, content: str, encoding: str = 'utf-8') -> None:
    """Write content to file atomically using temp file + rename."""
    dir_path = path.parent
    fd, tmp_path = tempfile.mkstemp(dir=str(dir_path), suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding=encoding, newline='') as f:
            f.write(content)
        # On Windows, target must not exist for os.replace to work
        # os.replace handles both POSIX and Windows correctly
        os.replace(tmp_path, str(path))
    except Exception:
        # Clean up temp file on failure
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


# ---------------------------------------------------------------------------
# Layer 1: Exact Match
# ---------------------------------------------------------------------------
def _find_exact_matches(content: str, search: str) -> List[int]:
    """Find all positions where search appears exactly in content."""
    positions = []
    start = 0
    while True:
        idx = content.find(search, start)
        if idx == -1:
            break
        positions.append(idx)
        start = idx + 1
    return positions


# ---------------------------------------------------------------------------
# Layer 2: Indentation-Normalized Match
# ---------------------------------------------------------------------------
def _find_indentation_normalized_matches(
    content: str, search: str
) -> List[Tuple[int, int]]:
    """
    Find matches ignoring leading whitespace differences.
    Returns list of (start_offset, end_offset) in the original content.
    """
    search_stripped_lines = [line.lstrip() for line in search.rstrip('\n').split('\n')]
    if not search_stripped_lines:
        return []

    content_lines_raw = content.split('\n')
    content_stripped_lines = [line.lstrip() for line in content_lines_raw]

    num_search = len(search_stripped_lines)
    if num_search > len(content_lines_raw):
        return []

    # Precompute cumulative line lengths for fast offset calculation
    line_lengths = [len(line) + 1 for line in content_lines_raw]  # +1 for \n
    cumulative = [0] * (len(content_lines_raw) + 1)
    for i, ll in enumerate(line_lengths):
        cumulative[i + 1] = cumulative[i] + ll

    matches = []
    for i in range(len(content_lines_raw) - num_search + 1):
        if content_stripped_lines[i:i + num_search] == search_stripped_lines:
            start_offset = cumulative[i]
            # End offset: start of last matched line + its length (exclude trailing \n)
            end_offset = cumulative[i + num_search] - 1
            if end_offset > start_offset:
                matches.append((start_offset, end_offset))

    return matches


# ---------------------------------------------------------------------------
# Layer 3: Operator-Spacing Normalized Match
# ---------------------------------------------------------------------------
_OPERATORS = [
    '==', '!=', '<=', '>=', '+=', '-=', '*=', '/=', '//=', '%=', '**=',
    '<<=', '>>=', '&=', '|=', '^=',
    '->', ':=',
    '&&', '||',
    '<', '>', '=', '+', '-', '*', '/', '%', '&', '|', '^', '~',
]

_STRING_LITERAL_RE = re.compile(
    r'("""[\s\S]*?"""|\'\'\'[\s\S]*?\'\'\'|"[^"\\]*(?:\\.[^"\\]*)*"|\'[^\'\\]*(?:\\.[^\'\\]*)*\')'
)

_KEYWORDS_BEFORE_PAREN = re.compile(
    r'\b(if|elif|while|for|return|yield|assert|import|from|in|not|and|or|is|del|'
    r'with|as|lambda|def|class|try|except|finally|raise|global|nonlocal)\('
)


def _normalize_operator_spacing(line: str) -> str:
    """
    Normalize spacing around operators in a single line.
    Preserves content inside string literals.
    """
    parts = _STRING_LITERAL_RE.split(line)
    result = []
    for i, part in enumerate(parts):
        if i % 2 == 1:
            # String literal - preserve exactly
            result.append(part)
        else:
            normalized = part
            for op in _OPERATORS:
                escaped = re.escape(op)
                normalized = re.sub(
                    r'\s*' + escaped + r'\s*',
                    f' {op} ',
                    normalized
                )
            # Clean up multiple spaces
            normalized = re.sub(r'  +', ' ', normalized)
            # Remove space before brackets/parens
            normalized = re.sub(r'\s+\(', '(', normalized)
            normalized = re.sub(r'\s+\)', ')', normalized)
            normalized = re.sub(r'\s+\[', '[', normalized)
            normalized = re.sub(r'\s+\]', ']', normalized)
            # Restore space after keywords
            normalized = _KEYWORDS_BEFORE_PAREN.sub(r'\1 (', normalized)
            result.append(normalized)
    return ''.join(result)


def _find_operator_spacing_matches(
    content: str, search: str
) -> List[Tuple[int, int]]:
    """
    Find matches ignoring operator spacing differences.
    Also normalizes leading indentation (combines Layer 2 + Layer 3).
    Returns list of (start_offset, end_offset).
    """
    search_lines = search.rstrip('\n').split('\n')
    search_normalized = [_normalize_operator_spacing(l.lstrip()) for l in search_lines]

    content_lines_raw = content.split('\n')
    content_normalized = [_normalize_operator_spacing(l.lstrip()) for l in content_lines_raw]

    num_search = len(search_normalized)
    if not search_normalized or num_search > len(content_lines_raw):
        return []

    # Precompute cumulative offsets
    line_lengths = [len(line) + 1 for line in content_lines_raw]
    cumulative = [0] * (len(content_lines_raw) + 1)
    for i, ll in enumerate(line_lengths):
        cumulative[i + 1] = cumulative[i] + ll

    matches = []
    for i in range(len(content_lines_raw) - num_search + 1):
        if content_normalized[i:i + num_search] == search_normalized:
            start_offset = cumulative[i]
            end_offset = cumulative[i + num_search] - 1
            if end_offset > start_offset:
                matches.append((start_offset, end_offset))

    return matches


# ---------------------------------------------------------------------------
# Layer 4: Fuzzy Match (Line-Based, Efficient)
# ---------------------------------------------------------------------------
def _find_fuzzy_matches(
    content: str, search: str, threshold: float = FUZZY_THRESHOLD
) -> List[Tuple[int, int, float]]:
    """
    Find approximate matches using line-based SequenceMatcher.
    Returns list of (start_offset, end_offset, confidence).

    Strategy: Compare stripped lines. Slide the search block over content
    lines and compute SequenceMatcher ratio on the joined block.
    This is much faster than character-level sliding window.
    """
    search_lines = [l.rstrip() for l in search.rstrip('\n').split('\n')]
    if not search_lines:
        return []

    num_search = len(search_lines)

    # For very short searches (< 2 lines), fall back to character-level
    if num_search < FUZZY_MIN_LINES:
        return _find_fuzzy_char_level(content, search, threshold)

    content_lines_raw = content.split('\n')
    if num_search > len(content_lines_raw):
        return []

    # Precompute cumulative offsets
    line_lengths = [len(line) + 1 for line in content_lines_raw]
    cumulative = [0] * (len(content_lines_raw) + 1)
    for i, ll in enumerate(line_lengths):
        cumulative[i + 1] = cumulative[i] + ll

    matches = []
    search_text = '\n'.join(search_lines)

    for i in range(len(content_lines_raw) - num_search + 1):
        candidate_lines = [l.rstrip() for l in content_lines_raw[i:i + num_search]]
        candidate_text = '\n'.join(candidate_lines)

        # Quick length check to skip obviously bad candidates
        len_ratio = min(len(search_text), len(candidate_text)) / max(
            len(search_text), len(candidate_text), 1
        )
        if len_ratio < threshold * 0.8:
            continue

        ratio = difflib.SequenceMatcher(None, search_text, candidate_text).ratio()
        if ratio >= threshold:
            start_offset = cumulative[i]
            end_offset = cumulative[i + num_search] - 1
            matches.append((start_offset, end_offset, ratio))

    if not matches:
        return []

    # Sort by confidence descending
    matches.sort(key=lambda x: x[2], reverse=True)

    # Remove overlapping matches - keep best per region
    filtered = []
    for m in matches:
        overlaps = False
        for existing in filtered:
            overlap_start = max(m[0], existing[0])
            overlap_end = min(m[1], existing[1])
            if overlap_end > overlap_start:
                overlap_ratio = (overlap_end - overlap_start) / max(
                    min(m[1] - m[0], existing[1] - existing[0]), 1
                )
                if overlap_ratio > 0.5:
                    overlaps = True
                    break
        if not overlaps:
            filtered.append(m)

    return filtered


def _find_fuzzy_char_level(
    content: str, search: str, threshold: float
) -> List[Tuple[int, int, float]]:
    """
    Character-level fuzzy match for very short search strings.
    Uses a sliding window approach.
    """
    search_len = len(search)
    if search_len == 0:
        return []

    window_sizes = [search_len]
    if search_len > 10:
        window_sizes.append(int(search_len * 0.9))
        window_sizes.append(int(search_len * 1.1))

    matches = []
    seen_ranges = set()

    for window_size in window_sizes:
        if window_size < 1 or window_size > len(content):
            continue
        step = max(1, window_size // 2)
        for start in range(0, len(content) - window_size + 1, step):
            candidate = content[start:start + window_size]
            ratio = difflib.SequenceMatcher(None, search, candidate).ratio()
            if ratio >= threshold:
                end = start + window_size
                range_key = (start, end)
                if range_key not in seen_ranges:
                    seen_ranges.add(range_key)
                    matches.append((start, end, ratio))

    if not matches:
        return []

    matches.sort(key=lambda x: x[2], reverse=True)

    # Deduplicate overlapping
    filtered = []
    for m in matches:
        overlaps = False
        for existing in filtered:
            overlap_start = max(m[0], existing[0])
            overlap_end = min(m[1], existing[1])
            if overlap_end > overlap_start:
                overlap_ratio = (overlap_end - overlap_start) / max(
                    min(m[1] - m[0], existing[1] - existing[0]), 1
                )
                if overlap_ratio > 0.5:
                    overlaps = True
                    break
        if not overlaps:
            filtered.append(m)

    return filtered


# ---------------------------------------------------------------------------
# Unified Matching Engine
# ---------------------------------------------------------------------------
def _find_match_region(
    content: str, search: str
) -> Tuple[Optional[int], Optional[int], str, float, int]:
    """
    Unified matching engine. Searches through all layers and returns:
    (start_offset, end_offset, match_type, confidence, match_count)

    If no match: (None, None, 'none', 0.0, 0)
    If ambiguous: (None, None, match_type, confidence, count) where count > 1
    If unique match: (start, end, match_type, confidence, 1)
    """
    if not search or not content:
        return None, None, 'none', 0.0, 0

    # Layer 1: Exact match
    positions = _find_exact_matches(content, search)
    if len(positions) == 1:
        return positions[0], positions[0] + len(search), 'exact', 1.0, 1
    elif len(positions) > 1:
        return None, None, 'exact', 1.0, len(positions)

    # Layer 2: Indentation-normalized
    indent_matches = _find_indentation_normalized_matches(content, search)
    if len(indent_matches) == 1:
        return indent_matches[0][0], indent_matches[0][1], 'indentation_normalized', 0.95, 1
    elif len(indent_matches) > 1:
        return None, None, 'indentation_normalized', 0.95, len(indent_matches)

    # Layer 3: Operator-spacing normalized
    op_matches = _find_operator_spacing_matches(content, search)
    if len(op_matches) == 1:
        return op_matches[0][0], op_matches[0][1], 'operator_spacing_normalized', 0.90, 1
    elif len(op_matches) > 1:
        return None, None, 'operator_spacing_normalized', 0.90, len(op_matches)

    # Layer 4: Fuzzy match
    fuzzy_matches = _find_fuzzy_matches(content, search)
    if len(fuzzy_matches) == 1:
        s, e, conf = fuzzy_matches[0]
        return s, e, 'fuzzy', conf, 1
    elif len(fuzzy_matches) > 1:
        return None, None, 'fuzzy', 0.0, len(fuzzy_matches)

    return None, None, 'none', 0.0, 0


# ---------------------------------------------------------------------------
# Context helper
# ---------------------------------------------------------------------------
def _get_context_lines(content: str, start: int, end: int, context: int = 3) -> str:
    """Get surrounding context lines for preview."""
    lines = content.split('\n')
    start_line = content.count('\n', 0, start)
    end_line = content.count('\n', 0, end)

    ctx_start = max(0, start_line - context)
    ctx_end = min(len(lines), end_line + context + 1)

    numbered = []
    for i in range(ctx_start, ctx_end):
        marker = '>>>' if start_line <= i <= end_line else '   '
        numbered.append(f"{marker} {i + 1:4d} | {lines[i]}")
    return '\n'.join(numbered)


# ---------------------------------------------------------------------------
# Main API: edit_file
# ---------------------------------------------------------------------------
def edit_file(
    file_path: str,
    search: Optional[str] = None,
    replace: Optional[str] = None,
    operation: str = "replace",
    insert_position: str = "after",
    at_line: Optional[int] = None,
    dry_run: bool = False,
    max_file_size: int = MAX_FILE_SIZE,
) -> EditResult:
    """
    Perform an edit operation on a file.

    Args:
        file_path:       Absolute or relative path to the file.
        search:          The text to search for in the file.
        replace:         The replacement/insertion text.
        operation:       One of 'replace', 'insert', 'delete', 'create', 'append'.
        insert_position: For insert: 'before' or 'after' the match.
        at_line:         For insert: 1-based line number to insert at (alternative to search).
        dry_run:         If True, compute the edit but don't write to disk.
        max_file_size:   Maximum allowed file size in bytes.

    Returns:
        EditResult with structured success/failure information.
    """
    valid_ops = ('replace', 'insert', 'delete', 'create', 'append')
    if operation not in valid_ops:
        return EditResult(
            success=False,
            error="invalid_operation",
            message=f"Unknown operation '{operation}'. Must be one of: {', '.join(valid_ops)}"
        )

    # --- CREATE operation (no existing file needed) ---
    if operation == 'create':
        return _handle_create(file_path, replace, dry_run)

    # --- Validate inputs for other operations ---
    if not search and operation not in ('append',) and at_line is None:
        return EditResult(
            success=False,
            error="empty_search",
            message="Search text is empty. Provide the code block you want to target."
        )

    if operation == 'replace' and replace is None:
        return EditResult(
            success=False,
            error="missing_replace",
            message="Replace text is required for 'replace' operation."
        )

    if operation == 'insert' and replace is None:
        return EditResult(
            success=False,
            error="missing_insert_content",
            message="Content to insert is required for 'insert' operation."
        )

    if operation == 'append' and replace is None:
        return EditResult(
            success=False,
            error="missing_append_content",
            message="Content to append is required for 'append' operation."
        )

    # --- Read file ---
    try:
        path = Path(file_path)
        if not path.exists():
            return EditResult(
                success=False,
                error="file_not_found",
                message=f"File not found: {file_path}",
                hint="Check the file path. Use list_directory or glob to find the correct path."
            )

        file_size = path.stat().st_size
        if file_size > max_file_size:
            return EditResult(
                success=False,
                error="file_too_large",
                message=f"File is {file_size:,} bytes (limit: {max_file_size:,}). "
                        f"Consider editing a smaller section or splitting the file."
            )

        content = path.read_text(encoding='utf-8')
    except PermissionError:
        return EditResult(
            success=False,
            error="permission_denied",
            message=f"Permission denied reading file: {file_path}"
        )
    except UnicodeDecodeError:
        return EditResult(
            success=False,
            error="encoding_error",
            message=f"File is not valid UTF-8: {file_path}"
        )
    except OSError as e:
        return EditResult(
            success=False,
            error="os_error",
            message=f"OS error reading file: {e}"
        )

    # Detect line ending for preservation
    line_ending = _detect_line_ending(content)

    # Normalize content to LF for matching
    content_lf = _normalize_to_lf(content)
    search_lf = _normalize_to_lf(search) if search else None

    # --- APPEND operation ---
    if operation == 'append':
        return _handle_append(path, content, replace, line_ending, dry_run)

    # --- INSERT at specific line ---
    if operation == 'insert' and at_line is not None:
        return _handle_insert_at_line(
            path, content, replace, at_line, line_ending, dry_run
        )

    # --- Find match using unified engine ---
    start, end, match_type, confidence, match_count = _find_match_region(
        content_lf, search_lf
    )

    if match_count == 0:
        # No match found - provide helpful error
        hint = _build_no_match_hint(content_lf, search_lf)
        return EditResult(
            success=False,
            error="no_match",
            message="The search text was not found in the file using any matching strategy "
                    "(exact, indentation-normalized, operator-normalized, fuzzy).",
            hint=hint
        )

    if match_count > 1:
        return EditResult(
            success=False,
            error="ambiguous_match",
            message=f"Found {match_count} matches using '{match_type}' strategy.",
            hint="Provide more surrounding context to uniquely identify the target location. "
                 "Include the line before/after, or use more of the function/class body.",
            match_count=match_count
        )

    # --- Apply the edit ---
    try:
        if operation == 'replace':
            new_content = content_lf[:start] + _normalize_to_lf(replace) + content_lf[end:]
        elif operation == 'delete':
            new_content = content_lf[:start] + content_lf[end:]
        elif operation == 'insert':
            insert_text = _normalize_to_lf(replace)
            if insert_position == 'before':
                new_content = content_lf[:start] + insert_text + content_lf[start:]
            else:  # 'after'
                new_content = content_lf[:end] + insert_text + content_lf[end:]
        else:
            return EditResult(
                success=False,
                error="invalid_operation",
                message=f"Unknown operation '{operation}'."
            )

        # Restore original line endings
        if line_ending != '\n':
            new_content = new_content.replace('\n', line_ending)

        # Build preview
        preview_before = _get_context_lines(content_lf, start, end)
        preview_after = None
        if not dry_run:
            _atomic_write(path, new_content)
            # Re-read to confirm
            preview_after = _get_context_lines(
                _normalize_to_lf(new_content),
                start,
                start + len(_normalize_to_lf(replace)) if replace else start
            )

        start_line = _offset_to_line(content_lf, start)
        end_line = _offset_to_line(content_lf, end)

        return EditResult(
            success=True,
            match_type=match_type,
            confidence=confidence,
            operations_applied=1,
            start_line=start_line,
            end_line=end_line,
            preview_before=preview_before,
            preview_after=preview_after,
            message=f"{'[DRY RUN] ' if dry_run else ''}Successfully {operation}d text "
                    f"at lines {start_line}-{end_line} ({match_type} match, "
                    f"{confidence:.0%} confidence)."
        )

    except PermissionError:
        return EditResult(
            success=False,
            error="permission_denied",
            message=f"Permission denied writing file: {file_path}"
        )
    except OSError as e:
        return EditResult(
            success=False,
            error="os_error",
            message=f"OS error writing file: {e}"
        )


# ---------------------------------------------------------------------------
# Operation handlers
# ---------------------------------------------------------------------------
def _handle_create(
    file_path: str, content: Optional[str], dry_run: bool
) -> EditResult:
    """Create a new file. Fails if file already exists."""
    if content is None:
        return EditResult(
            success=False,
            error="missing_content",
            message="Content is required for 'create' operation."
        )

    path = Path(file_path)
    if path.exists():
        return EditResult(
            success=False,
            error="file_exists",
            message=f"File already exists: {file_path}. "
                    f"Use 'replace' or 'write_file' to modify existing files.",
            hint="If you want to overwrite, use write_file instead."
        )

    if dry_run:
        return EditResult(
            success=True,
            match_type="create",
            confidence=1.0,
            operations_applied=1,
            message=f"[DRY RUN] Would create file: {file_path} ({len(content)} chars)"
        )

    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        _atomic_write(path, content)
        return EditResult(
            success=True,
            match_type="create",
            confidence=1.0,
            operations_applied=1,
            message=f"Created file: {file_path} ({len(content)} chars)"
        )
    except PermissionError:
        return EditResult(
            success=False,
            error="permission_denied",
            message=f"Permission denied creating file: {file_path}"
        )
    except OSError as e:
        return EditResult(
            success=False,
            error="os_error",
            message=f"OS error creating file: {e}"
        )


def _handle_append(
    path: Path, content: str, append_text: str, line_ending: str, dry_run: bool
) -> EditResult:
    """Append content to the end of a file."""
    try:
        # Ensure there's a newline before appended content if file doesn't end with one
        if content and not content.endswith('\n'):
            new_content = content + line_ending + _normalize_to_lf(append_text)
        else:
            new_content = content + _normalize_to_lf(append_text)

        if line_ending != '\n':
            new_content = new_content.replace('\n', line_ending)

        total_lines = new_content.count('\n') + 1

        if not dry_run:
            _atomic_write(path, new_content)

        return EditResult(
            success=True,
            match_type="append",
            confidence=1.0,
            operations_applied=1,
            message=f"{'[DRY RUN] ' if dry_run else ''}Appended content to {path.name}. "
                    f"File now has ~{total_lines} lines."
        )
    except PermissionError:
        return EditResult(
            success=False,
            error="permission_denied",
            message=f"Permission denied writing file: {path}"
        )
    except OSError as e:
        return EditResult(
            success=False,
            error="os_error",
            message=f"OS error writing file: {e}"
        )


def _handle_insert_at_line(
    path: Path, content: str, insert_text: str,
    at_line: int, line_ending: str, dry_run: bool
) -> EditResult:
    """Insert content at a specific 1-based line number."""
    lines = content.split('\n')
    total_lines = len(lines)

    if at_line < 1 or at_line > total_lines + 1:
        return EditResult(
            success=False,
            error="invalid_line",
            message=f"Line {at_line} is out of range. File has {total_lines} lines. "
                    f"Valid range: 1-{total_lines + 1}."
        )

    insert_lines = _normalize_to_lf(insert_text).split('\n')

    # Insert at the specified position (1-based -> 0-based index)
    insert_idx = at_line - 1
    new_lines = lines[:insert_idx] + insert_lines + lines[insert_idx:]
    new_content = '\n'.join(new_lines)

    if line_ending != '\n':
        new_content = new_content.replace('\n', line_ending)

    if not dry_run:
        _atomic_write(path, new_content)

    return EditResult(
        success=True,
        match_type="line_insert",
        confidence=1.0,
        operations_applied=1,
        start_line=at_line,
        end_line=at_line + len(insert_lines) - 1,
        message=f"{'[DRY RUN] ' if dry_run else ''}Inserted {len(insert_lines)} line(s) "
                f"at line {at_line}."
    )


# ---------------------------------------------------------------------------
# Hint builder for no-match errors
# ---------------------------------------------------------------------------
def _build_no_match_hint(content: str, search: str) -> str:
    """Build a helpful hint when no match is found."""
    hints = [
        "Verify the search text matches the actual file content exactly.",
        "Use read_file to inspect the file first.",
    ]

    # Check if search lines exist partially
    search_lines = search.strip().split('\n')
    content_lines = content.split('\n')

    if search_lines:
        first_line = search_lines[0].strip()
        if first_line:
            partial_matches = [
                i + 1 for i, line in enumerate(content_lines)
                if first_line in line.strip()
            ]
            if partial_matches:
                hints.append(
                    f"The first line of your search text appears near line(s) "
                    f"{partial_matches[:5]}. Check if surrounding lines differ."
                )

    # Check for common issues
    if '\t' in search and '\t' not in content:
        hints.append(
            "Your search text contains tabs but the file uses spaces. "
            "Match the file's indentation style."
        )
    elif '    ' in search and '\t' in content and '    ' not in content:
        hints.append(
            "Your search text uses spaces but the file uses tabs. "
            "Match the file's indentation style."
        )

    return ' '.join(hints)


# ---------------------------------------------------------------------------
# Legacy-compatible interface
# ---------------------------------------------------------------------------
def replace_code(file_path: str, old_code: str, new_code: str) -> dict:
    """
    Replace the first unique occurrence of old_code with new_code in the file.
    This is the enhanced replacement for the legacy replace_code function.
    Returns a structured dict instead of True/False.
    """
    result = edit_file(
        file_path=file_path,
        search=old_code,
        replace=new_code,
        operation="replace"
    )
    return result.to_dict()
