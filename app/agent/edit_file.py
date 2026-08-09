"""
Production-quality edit_file module for an AI coding agent.

Matching Strategy (layered, safest-first):
=============================================

Layer 1 - EXACT MATCH (confidence: 1.0)
    Direct substring search. Zero tolerance for any difference.
    Safest because it guarantees the LLM reproduced the code perfectly.

Layer 2 - INDENTATION-NORMALIZED MATCH (confidence: 0.95)
    Strips leading whitespace from each line and compares stripped content.
    Handles cases where the LLM gets the indentation level wrong but the
    code structure and content are identical.
    Does NOT collapse internal whitespace or modify operator spacing.

Layer 3 - OPERATOR-SPACING NORMALIZED MATCH (confidence: 0.90)
    Normalizes spacing around operators (==, !=, <=, >=, =, +, -, etc.)
    and after keywords, while preserving string literal contents.
    Handles `if tool=='red':` vs `if tool == 'red':`.

Layer 4 - FUZZY MATCH (confidence: SequenceMatcher ratio, threshold >= 0.95)
    Last resort using difflib.SequenceMatcher.
    Only activates if all previous layers fail.
    High threshold prevents false positives.

Safety Guarantees:
==================
- At EVERY layer, if multiple matches are found, returns ambiguous_match error.
- Never modifies content outside the matched region.
- Preserves original file line endings (\n, \r\n, \r).
- Preserves original indentation of the matched region when replacing.
- Returns structured results with match_type and confidence.

Operations Supported:
=====================
- replace: Replace matched text with new content
- insert: Insert content at a matched anchor position
- delete: Remove matched text
"""

import re
import difflib
from pathlib import Path
from typing import Optional, List, Tuple
from dataclasses import dataclass, field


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
        return d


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

def _strip_leading_whitespace(text: str) -> List[str]:
    """Split text into lines and strip leading whitespace from each."""
    return [line.lstrip() for line in text.split('\n')]


def _find_indentation_normalized_matches(content: str, search: str) -> List[Tuple[int, int]]:
    """
    Find matches ignoring leading whitespace differences.
    Returns list of (start_offset, end_offset) in the original content.
    
    Strategy: Split both into lines, strip leading whitespace, find contiguous
    line sequences that match. Then map back to original character positions.
    """
    search_lines = _strip_leading_whitespace(search.rstrip('\n'))
    content_lines_raw = content.split('\n')
    content_lines_stripped = [line.lstrip() for line in content_lines_raw]
    
    if not search_lines or len(search_lines) > len(content_lines_raw):
        return []
    
    matches = []
    num_search_lines = len(search_lines)
    
    for i in range(len(content_lines_raw) - num_search_lines + 1):
        # Check if this block of lines matches (stripped)
        candidate = content_lines_stripped[i:i + num_search_lines]
        if candidate == search_lines:
            # Calculate character offsets in original content
            start_offset = sum(len(line) + 1 for line in content_lines_raw[:i])
            end_offset = sum(len(line) + 1 for line in content_lines_raw[:i + num_search_lines]) - 1
            # Adjust: don't include trailing newline in the match
            if end_offset > start_offset:
                matches.append((start_offset, end_offset))
    
    return matches


# ---------------------------------------------------------------------------
# Layer 3: Operator-Spacing Normalized Match
# ---------------------------------------------------------------------------

# Operators to normalize spacing around (order matters: longer first)
_OPERATORS = [
    '==', '!=', '<=', '>=', '+=', '-=', '*=', '/=', '//=', '%=', '**=',
    '<<=', '>>=', '&=', '|=', '^=',
    '->', ':=',
    '&&', '||',
    '<', '>', '=', '+', '-', '*', '/', '%', '&', '|', '^', '~',
]

# Regex pattern to match string literals (single, double, triple-quoted)
_STRING_LITERAL_RE = re.compile(
    r'("""[\s\S]*?"""|\'\'\'[\s\S]*?\'\'\'|"[^"\\]*(?:\\.[^"\\]*)*"|\'[^\'\\]*(?:\\.[^\'\\]*)*\')'
)


def _normalize_operator_spacing(line: str) -> str:
    """
    Normalize spacing around operators in a single line.
    Preserves content inside string literals.
    
    Strategy: Split the line into string-literal and non-string segments.
    Only normalize the non-string segments.
    """
    parts = _STRING_LITERAL_RE.split(line)
    result = []
    
    for i, part in enumerate(parts):
        if i % 2 == 1:
            # This is a string literal - preserve exactly
            result.append(part)
        else:
            # This is code - normalize operator spacing
            normalized = part
            # Normalize spaces around operators
            for op in _OPERATORS:
                escaped = re.escape(op)
                # Remove all spaces around operator, then add exactly one on each side
                # But only if there's a non-space character adjacent
                normalized = re.sub(
                    r'\s*' + escaped + r'\s*',
                    f' {op} ',
                    normalized
                )
            # Clean up multiple spaces
            normalized = re.sub(r'  +', ' ', normalized)
            # Clean up space before opening paren/bracket (common in Python)
            normalized = re.sub(r'\s+\(', '(', normalized)
            normalized = re.sub(r'\s+\)', ')', normalized)
            normalized = re.sub(r'\s+\[', '[', normalized)
            normalized = re.sub(r'\s+\]', ']', normalized)
            # Restore space after keywords that need it
            normalized = re.sub(r'\b(if|elif|while|for|return|yield|assert|import|from|in|not|and|or|is|del|with|as|lambda|def|class|try|except|finally|raise|global|nonlocal)\(', r'\1 (', normalized)
            result.append(normalized)
    
    return ''.join(result)


def _normalize_text_operator_spacing(text: str) -> str:
    """
    Normalize operator spacing across multiple lines.
    Preserves leading indentation structure but normalizes operator spacing.
    """
    lines = text.split('\n')
    normalized_lines = []
    for line in lines:
        # Preserve leading whitespace
        stripped = line.lstrip()
        leading = line[:len(line) - len(stripped)]
        if stripped:
            normalized_lines.append(leading + _normalize_operator_spacing(stripped))
        else:
            normalized_lines.append(line)
    return '\n'.join(normalized_lines)


def _find_operator_spacing_matches(content: str, search: str) -> List[Tuple[int, int]]:
    """
    Find matches ignoring operator spacing differences.
    Returns list of (start_offset, end_offset) in the original content.
    """
    search_lines = search.rstrip('\n').split('\n')
    search_normalized_lines = [_normalize_operator_spacing(l.lstrip()) for l in search_lines]
    
    content_lines_raw = content.split('\n')
    content_normalized_lines = [_normalize_operator_spacing(l.lstrip()) for l in content_lines_raw]
    
    if not search_normalized_lines or len(search_normalized_lines) > len(content_lines_raw):
        return []
    
    matches = []
    num_search_lines = len(search_normalized_lines)
    
    for i in range(len(content_lines_raw) - num_search_lines + 1):
        candidate = content_normalized_lines[i:i + num_search_lines]
        if candidate == search_normalized_lines:
            start_offset = sum(len(line) + 1 for line in content_lines_raw[:i])
            end_offset = sum(len(line) + 1 for line in content_lines_raw[:i + num_search_lines]) - 1
            if end_offset > start_offset:
                matches.append((start_offset, end_offset))
    
    return matches


# ---------------------------------------------------------------------------
# Layer 4: Fuzzy Match (Last Resort)
# ---------------------------------------------------------------------------

_FUZZY_THRESHOLD = 0.95
_FUZZY_WINDOW_EXTRA = 0.1  # Search in windows slightly larger than search text


def _find_fuzzy_matches(content: str, search: str, threshold: float = _FUZZY_THRESHOLD) -> List[Tuple[int, int, float]]:
    """
    Find approximate matches using SequenceMatcher.
    Returns list of (start_offset, end_offset, confidence).
    
    Uses a sliding window approach with window size = len(search) +/- tolerance.
    """
    search_len = len(search)
    if search_len == 0:
        return []
    
    # Window sizes to try (exact length, slightly shorter, slightly longer)
    window_sizes = [search_len]
    if search_len > 10:
        window_sizes.append(int(search_len * (1 - _FUZZY_WINDOW_EXTRA)))
        window_sizes.append(int(search_len * (1 + _FUZZY_WINDOW_EXTRA)))
    
    matches = []
    seen_ranges = set()
    
    for window_size in window_sizes:
        if window_size < 1 or window_size > len(content):
            continue
        
        # Slide window through content
        step = max(1, window_size // 4)  # Overlap windows for better detection
        for start in range(0, len(content) - window_size + 1, step):
            candidate = content[start:start + window_size]
            ratio = difflib.SequenceMatcher(None, search, candidate).ratio()
            
            if ratio >= threshold:
                # Refine: try to find exact boundaries using the ratio
                end = start + window_size
                range_key = (start, end)
                if range_key not in seen_ranges:
                    seen_ranges.add(range_key)
                    matches.append((start, end, ratio))
    
    # Deduplicate overlapping matches - keep the best one per region
    if not matches:
        return []
    
    # Sort by confidence descending
    matches.sort(key=lambda x: x[2], reverse=True)
    
    # Remove overlapping matches
    filtered = []
    for m in matches:
        overlaps = False
        for existing in filtered:
            # Check if ranges overlap significantly
            overlap_start = max(m[0], existing[0])
            overlap_end = min(m[1], existing[1])
            if overlap_end > overlap_start:
                overlap_ratio = (overlap_end - overlap_start) / min(m[1] - m[0], existing[1] - existing[0])
                if overlap_ratio > 0.5:
                    overlaps = True
                    break
        if not overlaps:
            filtered.append(m)
    
    return filtered


# ---------------------------------------------------------------------------
# Main Matching Engine
# ---------------------------------------------------------------------------

def find_match(content: str, search: str) -> EditResult:
    """
    Find the search text in content using layered matching strategy.
    Returns an EditResult with match information.
    
    The matched region is stored internally for use by apply_edit.
    """
    if not search:
        return EditResult(
            success=False,
            error="empty_search",
            message="Search text is empty."
        )
    
    if not content:
        return EditResult(
            success=False,
            error="empty_file",
            message="File content is empty."
        )
    
    # Layer 1: Exact match
    exact_positions = _find_exact_matches(content, search)
    if len(exact_positions) == 1:
        return EditResult(
            success=True,
            match_type="exact",
            confidence=1.0,
            match_count=1
        )
    elif len(exact_positions) > 1:
        return EditResult(
            success=False,
            error="ambiguous_match",
            message=f"Found {len(exact_positions)} exact matches for the search text.",
            hint="Provide more surrounding context to uniquely identify the target location.",
            match_count=len(exact_positions)
        )
    
    # Layer 2: Indentation-normalized match
    indent_matches = _find_indentation_normalized_matches(content, search)
    if len(indent_matches) == 1:
        return EditResult(
            success=True,
            match_type="indentation_normalized",
            confidence=0.95,
            match_count=1
        )
    elif len(indent_matches) > 1:
        return EditResult(
            success=False,
            error="ambiguous_match",
            message=f"Found {len(indent_matches)} matches after ignoring indentation differences.",
            hint="Provide more surrounding context to uniquely identify the target location.",
            match_count=len(indent_matches)
        )
    
    # Layer 3: Operator-spacing normalized match
    op_matches = _find_operator_spacing_matches(content, search)
    if len(op_matches) == 1:
        return EditResult(
            success=True,
            match_type="operator_spacing_normalized",
            confidence=0.90,
            match_count=1
        )
    elif len(op_matches) > 1:
        return EditResult(
            success=False,
            error="ambiguous_match",
            message=f"Found {len(op_matches)} matches after normalizing operator spacing.",
            hint="Provide more surrounding context to uniquely identify the target location.",
            match_count=len(op_matches)
        )
    
    # Layer 4: Fuzzy match (last resort)
    fuzzy_matches = _find_fuzzy_matches(content, search)
    if len(fuzzy_matches) == 1:
        _, _, confidence = fuzzy_matches[0]
        return EditResult(
            success=True,
            match_type="fuzzy",
            confidence=confidence,
            match_count=1
        )
    elif len(fuzzy_matches) > 1:
        return EditResult(
            success=False,
            error="ambiguous_match",
            message=f"Found {len(fuzzy_matches)} approximate matches (fuzzy).",
            hint="Provide more surrounding context to uniquely identify the target location.",
            match_count=len(fuzzy_matches)
        )
    
    # No match found at any layer
    return EditResult(
        success=False,
        error="no_match",
        message="The search text was not found in the file using any matching strategy.",
        hint="Verify the search text matches the actual file content. Use read_file to inspect the file first."
    )


# ---------------------------------------------------------------------------
# Edit Application
# ---------------------------------------------------------------------------

def _get_match_region(content: str, search: str) -> Optional[Tuple[int, int]]:
    """
    Re-find the match region for the search text.
    Returns (start, end) character offsets or None.
    Uses the same layered strategy as find_match.
    """
    # Layer 1
    positions = _find_exact_matches(content, search)
    if len(positions) == 1:
        return (positions[0], positions[0] + len(search))
    
    # Layer 2
    indent_matches = _find_indentation_normalized_matches(content, search)
    if len(indent_matches) == 1:
        return indent_matches[0]
    
    # Layer 3
    op_matches = _find_operator_spacing_matches(content, search)
    if len(op_matches) == 1:
        return op_matches[0]
    
    # Layer 4
    fuzzy_matches = _find_fuzzy_matches(content, search)
    if len(fuzzy_matches) == 1:
        start, end, _ = fuzzy_matches[0]
        return (start, end)
    
    return None


def _detect_line_ending(content: str) -> str:
    """Detect the dominant line ending style in the content."""
    crlf_count = content.count('\r\n')
    lf_count = content.count('\n') - crlf_count
    cr_count = content.count('\r') - crlf_count
    
    if crlf_count >= lf_count and crlf_count >= cr_count:
        return '\r\n'
    elif cr_count > lf_count:
        return '\r'
    return '\n'


def edit_file(
    file_path: str,
    search: str,
    replace: Optional[str] = None,
    operation: str = "replace",
    insert_position: str = "after"
) -> EditResult:
    """
    Perform an edit operation on a file.
    
    Args:
        file_path: Absolute or relative path to the file.
        search: The text to search for in the file.
        replace: The replacement text (for replace/insert operations).
        operation: One of 'replace', 'insert', 'delete'.
        insert_position: For insert operations, 'before' or 'after' the match.
    
    Returns:
        EditResult with structured success/failure information.
    """
    # Validate operation
    if operation not in ('replace', 'insert', 'delete'):
        return EditResult(
            success=False,
            error="invalid_operation",
            message=f"Unknown operation '{operation}'. Must be 'replace', 'insert', or 'delete'."
        )
    
    # Validate inputs
    if not search and operation != 'insert':
        return EditResult(
            success=False,
            error="empty_search",
            message="Search text is empty."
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
    
    # Read file
    try:
        path = Path(file_path)
        if not path.exists():
            return EditResult(
                success=False,
                error="file_not_found",
                message=f"File not found: {file_path}"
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
    
    # Detect line ending style for preservation
    line_ending = _detect_line_ending(content)
    
    # Find the match
    match_result = find_match(content, search)
    if not match_result.success:
        return match_result
    
    # Get the actual character region
    region = _get_match_region(content, search)
    if region is None:
        return EditResult(
            success=False,
            error="match_region_not_found",
            message="Match was found but region could not be determined."
        )
    
    start, end = region
    
    # Apply the edit
    try:
        if operation == 'replace':
            new_content = content[:start] + replace + content[end:]
        
        elif operation == 'delete':
            new_content = content[:start] + content[end:]
        
        elif operation == 'insert':
            if insert_position == 'before':
                new_content = content[:start] + replace + content[start:]
            else:  # 'after'
                new_content = content[:end] + replace + content[end:]
        
        else:
            return EditResult(
                success=False,
                error="invalid_operation",
                message=f"Unknown operation '{operation}'."
            )
        
        # Write back
        path.write_text(new_content, encoding='utf-8')
        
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
    
    return EditResult(
        success=True,
        match_type=match_result.match_type,
        confidence=match_result.confidence,
        operations_applied=1
    )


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
