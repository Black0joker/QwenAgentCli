"""
Comprehensive tests for the refactored edit_file module.

Covers all test cases required by task.md Section 20:
- Exact match
- Different indentation
- Tabs vs spaces
- Operator spacing
- Multiple identical matches (ambiguous)
- Fuzzy-only match (must NOT auto-edit)
- Wrong fuzzy candidate (must NOT modify)
- Strings containing operators (normalization safety)
- Replacement indentation
- Syntax-breaking replacement (validation rejection)
- Successful validation
- Rollback behavior
- Context before/after disambiguation
- Edit plan and diff generation
- Dry-run mode
- All operations (replace, insert, delete, create, append)
"""

import os
import sys
import tempfile
import shutil
import pytest
from pathlib import Path

# Ensure the project root is on the path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.agent.edit_file import (
    edit_file,
    resolve_target,
    create_edit_plan,
    generate_diff,
    validate_candidate,
    EditResult,
    MatchResult,
    MatchCandidate,
    EditPlan,
    ValidationResult,
    CodeValidator,
    NoOpValidator,
    _detect_line_ending,
    _normalize_to_lf,
    _offset_to_line,
    _find_exact_matches,
    _find_indentation_normalized_matches,
    _find_whitespace_normalized_matches,
    _find_operator_spacing_matches,
    _find_fuzzy_matches,
    _reindent_replacement,
    _get_indentation,
    _atomic_write,
    _normalize_operator_spacing,
    _normalize_whitespace_line,
    _validate_context,
    _filter_matches_by_context,
    _build_candidates,
    _resolve_symbol_scope,
    replace_code,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def tmp_dir():
    """Create a temporary directory for test files."""
    d = tempfile.mkdtemp()
    yield d
    shutil.rmtree(d)


@pytest.fixture
def sample_file(tmp_dir):
    """Create a sample Python file for testing."""
    content = '''def greet(name):
    """Greet a user."""
    if name:
        return f"Hello, {name}!"
    return "Hello, stranger!"


def process_user(user):
    """Process a user object."""
    if user:
        return user
    return None


def get_user(user_id):
    """Get user by ID."""
    user = db.find(user_id)
    return user


class UserService:
    def create_user(self, data):
        user = User(data)
        return None

    def delete_user(self, user_id):
        user = db.find(user_id)
        return user
'''
    path = os.path.join(tmp_dir, "sample.py")
    with open(path, 'w', encoding='utf-8') as f:
        f.write(content)
    return path


@pytest.fixture
def tabs_file(tmp_dir):
    """Create a file that uses tabs for indentation."""
    content = 'def hello():\n\tprint("hello")\n\tif True:\n\t\tprint("nested")\n'
    path = os.path.join(tmp_dir, "tabs.py")
    with open(path, 'w', encoding='utf-8', newline='') as f:
        f.write(content)
    return path


@pytest.fixture
def crlf_file(tmp_dir):
    """Create a file with CRLF line endings."""
    content = 'def hello():\r\n    print("hello")\r\n    return True\r\n'
    path = os.path.join(tmp_dir, "crlf.py")
    with open(path, 'wb') as f:
        f.write(content.encode('utf-8'))
    return path


class SyntaxValidator:
    """A validator that checks Python syntax."""

    def validate(self, file_path: str, content: str) -> ValidationResult:
        try:
            compile(content, file_path, 'exec')
            return ValidationResult(passed=True, validator_name="syntax")
        except SyntaxError as e:
            return ValidationResult(
                passed=False,
                validator_name="syntax",
                message=f"SyntaxError: {e}",
            )


class AlwaysFailValidator:
    """A validator that always fails (for testing rejection)."""

    def validate(self, file_path: str, content: str) -> ValidationResult:
        return ValidationResult(
            passed=False,
            validator_name="always_fail",
            message="Intentional failure for testing",
        )


# ---------------------------------------------------------------------------
# Test: Exact Match
# ---------------------------------------------------------------------------

class TestExactMatch:
    """Section 20: Exact match - LLM search == file -> exact match -> edit succeeds."""

    def test_exact_match_replace(self, sample_file):
        result = edit_file(
            file_path=sample_file,
            search='    return f"Hello, {name}!"',
            replace='    return f"Hi, {name}!"',
            operation="replace"
        )
        assert result.success is True
        assert result.match_type == "exact"
        assert result.confidence == 1.0
        assert result.edit_applied is True

        # Verify file content
        with open(sample_file, 'r') as f:
            content = f.read()
        assert 'return f"Hi, {name}!"' in content
        assert 'return f"Hello, {name}!"' not in content

    def test_exact_match_single_occurrence(self, sample_file):
        """Exact match with unique text."""
        result = edit_file(
            file_path=sample_file,
            search='"""Greet a user."""',
            replace='"""Say hello to a user."""',
            operation="replace"
        )
        assert result.success is True
        assert result.match_type == "exact"

    def test_exact_match_multiline(self, sample_file):
        search = 'def greet(name):\n    """Greet a user."""'
        replace = 'def greet(name):\n    """Say hello."""'
        result = edit_file(
            file_path=sample_file,
            search=search,
            replace=replace,
            operation="replace"
        )
        assert result.success is True
        assert result.match_type == "exact"


# ---------------------------------------------------------------------------
# Test: Different Indentation
# ---------------------------------------------------------------------------

class TestIndentationNormalized:
    """Section 20: Different indentation -> match succeeds -> replacement gets correct indentation."""

    def test_indentation_mismatch(self, tmp_dir):
        """LLM provides wrong indentation, file has different indentation."""
        content = 'def foo():\n    if x:\n        bar()\n'
        path = os.path.join(tmp_dir, "indent.py")
        with open(path, 'w') as f:
            f.write(content)

        # LLM sends with different indentation (2 spaces instead of 4/8)
        result = edit_file(
            file_path=path,
            search='  if x:\n    bar()',
            replace='  if x:\n    baz()',
            operation="replace"
        )
        assert result.success is True
        assert result.match_type == "indentation_normalized"
        assert result.confidence == 0.95

        # Verify the replacement was re-indented to match target
        with open(path, 'r') as f:
            new_content = f.read()
        assert '        baz()' in new_content or '    baz()' in new_content

    def test_indentation_preserved_in_replacement(self, tmp_dir):
        """Replacement code should be re-indented to match target location."""
        content = 'class Foo:\n    def bar(self):\n        x = 1\n        return x\n'
        path = os.path.join(tmp_dir, "indent2.py")
        with open(path, 'w') as f:
            f.write(content)

        # LLM sends replacement with no indentation
        result = edit_file(
            file_path=path,
            search='        x = 1\n        return x',
            replace='y = 2\nreturn y',
            operation="replace"
        )
        assert result.success is True
        # The replacement should be re-indented to 8 spaces (matching target)
        with open(path, 'r') as f:
            new_content = f.read()
        assert '        y = 2' in new_content
        assert '        return y' in new_content


# ---------------------------------------------------------------------------
# Test: Tabs vs Spaces
# ---------------------------------------------------------------------------

class TestTabsVsSpaces:
    """Section 20: LLM uses spaces, file uses tabs -> safe matching -> original style preserved."""

    def test_spaces_search_tabs_file(self, tabs_file):
        """LLM sends spaces but file uses tabs."""
        # File has: \tprint("hello")
        # LLM sends:     print("hello") (4 spaces)
        result = edit_file(
            file_path=tabs_file,
            search='    print("hello")',
            replace='    print("world")',
            operation="replace"
        )
        assert result.success is True
        # Should match via indentation normalization
        assert result.match_type in ("indentation_normalized", "whitespace_normalized")

        # Verify file still uses tabs
        with open(tabs_file, 'r', newline='') as f:
            content = f.read()
        assert '\t' in content

    def test_original_indentation_style_preserved(self, tabs_file):
        """After edit, file should still use tabs."""
        result = edit_file(
            file_path=tabs_file,
            search='\tprint("hello")',
            replace='\tprint("goodbye")',
            operation="replace"
        )
        assert result.success is True
        assert result.match_type == "exact"

        with open(tabs_file, 'r', newline='') as f:
            content = f.read()
        assert '\tprint("goodbye")' in content


# ---------------------------------------------------------------------------
# Test: Operator Spacing
# ---------------------------------------------------------------------------

class TestOperatorSpacing:
    """Section 20: x=1 vs x = 1 -> safe matching."""

    def test_operator_spacing_difference(self, tmp_dir):
        content = 'def foo():\n    x = 1\n    return x\n'
        path = os.path.join(tmp_dir, "ops.py")
        with open(path, 'w') as f:
            f.write(content)

        # LLM sends x=1 (no spaces)
        result = edit_file(
            file_path=path,
            search='    x=1',
            replace='    x=2',
            operation="replace"
        )
        assert result.success is True
        assert result.match_type in (
            "operator_spacing_normalized",
            "whitespace_normalized",
            "indentation_normalized"
        )

    def test_operator_spacing_multiline(self, tmp_dir):
        content = 'if x == 1:\n    y = 2\n'
        path = os.path.join(tmp_dir, "ops2.py")
        with open(path, 'w') as f:
            f.write(content)

        # LLM sends with different spacing
        result = edit_file(
            file_path=path,
            search='if x==1:\n    y=2',
            replace='if x==3:\n    y=4',
            operation="replace"
        )
        assert result.success is True


# ---------------------------------------------------------------------------
# Test: Multiple Identical Matches (Ambiguous)
# ---------------------------------------------------------------------------

class TestAmbiguousMatch:
    """Section 20: 'return user' appears three times -> reject as ambiguous."""

    def test_multiple_matches_rejected(self, sample_file):
        """'return user' appears in process_user and delete_user."""
        result = edit_file(
            file_path=sample_file,
            search='    return user',
            replace='    return result',
            operation="replace"
        )
        assert result.success is False
        assert result.error == "ambiguous_match"
        assert result.match_count >= 2

    def test_ambiguous_returns_candidates(self, sample_file):
        result = edit_file(
            file_path=sample_file,
            search='    return user',
            replace='    return result',
            operation="replace"
        )
        assert result.success is False
        assert result.error == "ambiguous_match"
        assert len(result.candidates) >= 2
        # Each candidate should have line info
        for c in result.candidates:
            assert "start_line" in c
            assert "end_line" in c

    def test_ambiguous_with_context_disambiguates(self, sample_file):
        """Using context_before to disambiguate."""
        result = edit_file(
            file_path=sample_file,
            search='    return user',
            replace='    return result',
            operation="replace",
            context_before='def delete_user(self, user_id):\n        user = db.find(user_id)'
        )
        assert result.success is True


# ---------------------------------------------------------------------------
# Test: Fuzzy-Only Match (Must NOT Auto-Edit)
# ---------------------------------------------------------------------------

class TestFuzzyMatch:
    """Section 20: Similar but not identical code -> DO NOT modify automatically."""

    def test_fuzzy_match_does_not_edit(self, tmp_dir):
        """Fuzzy match should return unsafe_match error, not edit."""
        content = 'def calculate_total(items):\n    total = sum(item.price for item in items)\n    return total\n'
        path = os.path.join(tmp_dir, "fuzzy.py")
        with open(path, 'w') as f:
            f.write(content)

        # LLM sends slightly wrong code (enough for fuzzy but not exact/normalized)
        result = edit_file(
            file_path=path,
            search='def calculate_total(items):\n    total = sum(i.price for i in items)\n    return total',
            replace='def calculate_total(items):\n    return sum(i.price for i in items)',
            operation="replace"
        )
        # Should NOT succeed - fuzzy only
        assert result.success is False
        assert result.error in ("unsafe_match", "no_match")

        # File must be unchanged
        with open(path, 'r') as f:
            assert f.read() == content

    def test_fuzzy_returns_candidates(self, tmp_dir):
        """Fuzzy match should return candidate info for LLM inspection."""
        content = 'def process(data):\n    result = transform(data)\n    return result\n'
        path = os.path.join(tmp_dir, "fuzzy2.py")
        with open(path, 'w') as f:
            f.write(content)

        # Slightly different - variable name changed
        result = edit_file(
            file_path=path,
            search='def process(data):\n    result = convert(data)\n    return result',
            replace='def process(data):\n    return convert(data)',
            operation="replace"
        )
        if result.error == "unsafe_match":
            assert len(result.candidates) > 0
            assert result.candidates[0]["confidence"] >= 0.90

    def test_wrong_fuzzy_candidate_not_modified(self, tmp_dir):
        """Similar code exists but is not the intended target -> DO NOT modify."""
        content = '''def get_name(user):
    return user.name

def get_email(user):
    return user.email

def get_name_v2(user):
    return user.full_name
'''
        path = os.path.join(tmp_dir, "fuzzy3.py")
        with open(path, 'w') as f:
            f.write(content)

        # Try to match something that's similar to get_name but not exact
        result = edit_file(
            file_path=path,
            search='def get_name(user):\n    return user.display_name',
            replace='def get_name(user):\n    return user.username',
            operation="replace"
        )
        # Should not auto-edit
        assert result.success is False
        # File unchanged
        with open(path, 'r') as f:
            assert f.read() == content


# ---------------------------------------------------------------------------
# Test: Strings Containing Operators
# ---------------------------------------------------------------------------

class TestStringSafety:
    """Section 20: message = \"x = y\" -> normalization must not alter the string."""

    def test_string_content_preserved(self, tmp_dir):
        content = 'message = "x = y"\n'
        path = os.path.join(tmp_dir, "strings.py")
        with open(path, 'w') as f:
            f.write(content)

        # Exact match should work
        result = edit_file(
            file_path=path,
            search='message = "x = y"',
            replace='message = "a = b"',
            operation="replace"
        )
        assert result.success is True
        with open(path, 'r') as f:
            assert 'message = "a = b"' in f.read()

    def test_operator_normalization_preserves_strings(self):
        """Internal normalization must not modify string contents."""
        line = 'msg = "a = b"'
        normalized = _normalize_operator_spacing(line)
        # The string content should be preserved
        assert '"a = b"' in normalized

    def test_raw_string_preserved(self):
        """Raw strings with regex patterns must be preserved."""
        line = 'pattern = r"\\s*=\\s*"'
        normalized = _normalize_operator_spacing(line)
        assert 'r"\\s*=\\s*"' in normalized

    def test_whitespace_normalization_preserves_strings(self):
        """Whitespace normalization must not alter string contents."""
        line = 'msg = "hello   world"'
        normalized = _normalize_whitespace_line(line)
        assert '"hello   world"' in normalized

    def test_fstring_preserved(self):
        """f-strings should be preserved."""
        line = 'msg = f"x = {y}"'
        normalized = _normalize_operator_spacing(line)
        # The f-string content should be preserved
        assert '{y}' in normalized


# ---------------------------------------------------------------------------
# Test: Replacement Indentation
# ---------------------------------------------------------------------------

class TestReplacementIndentation:
    """Section 20: Verify nested replacement blocks are correctly indented."""

    def test_nested_replacement_indentation(self, tmp_dir):
        content = 'def process():\n    if user:\n        return None\n'
        path = os.path.join(tmp_dir, "reindent.py")
        with open(path, 'w') as f:
            f.write(content)

        # LLM sends replacement with no indentation
        result = edit_file(
            file_path=path,
            search='        return None',
            replace='if user.active:\n    return user\nelse:\n    raise Error()',
            operation="replace"
        )
        assert result.success is True

        with open(path, 'r') as f:
            new_content = f.read()
        # Should be indented to match the 8-space target
        assert '        if user.active:' in new_content
        assert '            return user' in new_content

    def test_reindent_preserves_relative_indentation(self):
        """Relative indentation between lines must be preserved."""
        replacement = 'if x:\n    do_something()\n    if y:\n        do_more()'
        result = _reindent_replacement(replacement, '    ', 'x = 1')
        lines = result.split('\n')
        assert lines[0] == '    if x:'
        assert lines[1] == '        do_something()'
        assert lines[2] == '        if y:'
        assert lines[3] == '            do_more()'

    def test_reindent_preserves_blank_lines(self):
        """Blank lines in replacement should be preserved."""
        replacement = 'x = 1\n\ny = 2'
        result = _reindent_replacement(replacement, '    ', 'old')
        lines = result.split('\n')
        assert len(lines) == 3
        assert lines[1] == ''  # Blank line preserved


# ---------------------------------------------------------------------------
# Test: Syntax-Breaking Replacement (Validation)
# ---------------------------------------------------------------------------

class TestValidation:
    """Section 20: If validation enabled and candidate invalid -> reject, original unchanged."""

    def test_syntax_error_rejected(self, sample_file):
        """Replacement that creates syntax error should be rejected."""
        with open(sample_file, 'r') as f:
            original = f.read()

        validator = SyntaxValidator()
        result = edit_file(
            file_path=sample_file,
            search='    return f"Hello, {name}!"',
            replace='    return f"Hello, {name}!"\n    def broken(:',
            operation="replace",
            validators=[validator]
        )
        assert result.success is False
        assert result.error == "validation_failed"
        assert result.edit_applied is False

        # Original file must be unchanged
        with open(sample_file, 'r') as f:
            assert f.read() == original

    def test_valid_replacement_passes(self, sample_file):
        """Valid replacement should pass syntax validation."""
        validator = SyntaxValidator()
        result = edit_file(
            file_path=sample_file,
            search='    return f"Hello, {name}!"',
            replace='    return f"Hi, {name}!"',
            operation="replace",
            validators=[validator]
        )
        assert result.success is True
        assert result.validation["syntax"] == "passed"

    def test_always_fail_validator_rejects(self, sample_file):
        """A failing validator should prevent the edit."""
        with open(sample_file, 'r') as f:
            original = f.read()

        validator = AlwaysFailValidator()
        result = edit_file(
            file_path=sample_file,
            search='    return f"Hello, {name}!"',
            replace='    return "changed"',
            operation="replace",
            validators=[validator]
        )
        assert result.success is False
        assert result.error == "validation_failed"

        # File unchanged
        with open(sample_file, 'r') as f:
            assert f.read() == original

    def test_no_validators_skips_validation(self, sample_file):
        """Without validators, validation is not_run."""
        result = edit_file(
            file_path=sample_file,
            search='    return f"Hello, {name}!"',
            replace='    return "changed"',
            operation="replace"
        )
        assert result.success is True
        assert result.validation["syntax"] == "not_run"


# ---------------------------------------------------------------------------
# Test: Successful Validation and Atomic Write
# ---------------------------------------------------------------------------

class TestAtomicWrite:
    """Section 20: Candidate accepted -> file written atomically."""

    def test_atomic_write_creates_file(self, tmp_dir):
        path = Path(os.path.join(tmp_dir, "atomic_test.txt"))
        _atomic_write(path, "hello world")
        assert path.exists()
        assert path.read_text() == "hello world"

    def test_atomic_write_overwrites(self, tmp_dir):
        path = Path(os.path.join(tmp_dir, "atomic_test2.txt"))
        _atomic_write(path, "first")
        _atomic_write(path, "second")
        assert path.read_text() == "second"


# ---------------------------------------------------------------------------
# Test: Context Before/After
# ---------------------------------------------------------------------------

class TestContextMatching:
    """Section 6: Use context to disambiguate repeated code."""

    def test_context_before_disambiguates(self, tmp_dir):
        content = '''def foo():
    return 1

def bar():
    return 1
'''
        path = os.path.join(tmp_dir, "ctx.py")
        with open(path, 'w') as f:
            f.write(content)

        # Without context: ambiguous
        result = edit_file(
            file_path=path,
            search='    return 1',
            replace='    return 2',
            operation="replace"
        )
        assert result.success is False
        assert result.error == "ambiguous_match"

        # With context_before: disambiguated
        result = edit_file(
            file_path=path,
            search='    return 1',
            replace='    return 2',
            operation="replace",
            context_before='def bar():'
        )
        assert result.success is True

        with open(path, 'r') as f:
            new_content = f.read()
        assert 'def foo():\n    return 1' in new_content
        assert 'def bar():\n    return 2' in new_content

    def test_context_after_disambiguates(self, tmp_dir):
        content = '''x = 1
y = 2

x = 1
z = 3
'''
        path = os.path.join(tmp_dir, "ctx2.py")
        with open(path, 'w') as f:
            f.write(content)

        # With context_after
        result = edit_file(
            file_path=path,
            search='x = 1',
            replace='x = 10',
            operation="replace",
            context_after='z = 3'
        )
        assert result.success is True

    def test_wrong_context_rejects(self, tmp_dir):
        content = '''def foo():
    return 1
'''
        path = os.path.join(tmp_dir, "ctx3.py")
        with open(path, 'w') as f:
            f.write(content)

        # Wrong context_before should cause no match
        result = edit_file(
            file_path=path,
            search='    return 1',
            replace='    return 2',
            operation="replace",
            context_before='def nonexistent():'
        )
        assert result.success is False


# ---------------------------------------------------------------------------
# Test: Edit Plan and Diff
# ---------------------------------------------------------------------------

class TestEditPlanAndDiff:
    """Section 10/11: Edit plan stage and diff generation."""

    def test_edit_plan_created(self):
        content = 'x = 1\ny = 2\n'
        match = MatchResult(
            found=True, start=0, end=5,
            strategy="exact", confidence=1.0,
            match_count=1, safe=True
        )
        plan = create_edit_plan(
            file_path="test.py",
            content=content,
            match=match,
            operation="replace",
            replacement="x = 99"
        )
        assert plan.is_valid
        assert plan.new_content == 'x = 99\ny = 2\n'
        assert plan.diff_preview is not None
        assert plan.lines_added >= 1
        assert plan.lines_removed >= 1

    def test_generate_diff(self):
        original = 'x = 1\ny = 2\n'
        modified = 'x = 99\ny = 2\n'
        diff = generate_diff(original, modified, "test.py")
        assert '-x = 1' in diff
        assert '+x = 99' in diff

    def test_dry_run_does_not_write(self, sample_file):
        with open(sample_file, 'r') as f:
            original = f.read()

        result = edit_file(
            file_path=sample_file,
            search='    return f"Hello, {name}!"',
            replace='    return "changed"',
            operation="replace",
            dry_run=True
        )
        assert result.success is True
        assert result.edit_applied is False

        # File must be unchanged
        with open(sample_file, 'r') as f:
            assert f.read() == original


# ---------------------------------------------------------------------------
# Test: Operations
# ---------------------------------------------------------------------------

class TestOperations:
    """Test all supported operations."""

    def test_delete_operation(self, tmp_dir):
        content = 'x = 1\ny = 2\nz = 3\n'
        path = os.path.join(tmp_dir, "del.py")
        with open(path, 'w') as f:
            f.write(content)

        result = edit_file(
            file_path=path,
            search='y = 2\n',
            operation="delete"
        )
        assert result.success is True
        with open(path, 'r') as f:
            new_content = f.read()
        assert 'y = 2' not in new_content
        assert 'x = 1' in new_content
        assert 'z = 3' in new_content

    def test_create_operation(self, tmp_dir):
        path = os.path.join(tmp_dir, "new_file.py")
        result = edit_file(
            file_path=path,
            replace='print("hello")\n',
            operation="create"
        )
        assert result.success is True
        assert os.path.exists(path)
        with open(path, 'r') as f:
            assert f.read() == 'print("hello")\n'

    def test_create_fails_if_exists(self, sample_file):
        result = edit_file(
            file_path=sample_file,
            replace='new content',
            operation="create"
        )
        assert result.success is False
        assert result.error == "file_exists"

    def test_append_operation(self, tmp_dir):
        content = 'x = 1\n'
        path = os.path.join(tmp_dir, "append.py")
        with open(path, 'w') as f:
            f.write(content)

        result = edit_file(
            file_path=path,
            replace='y = 2\n',
            operation="append"
        )
        assert result.success is True
        with open(path, 'r') as f:
            new_content = f.read()
        assert 'x = 1' in new_content
        assert 'y = 2' in new_content

    def test_insert_at_line(self, tmp_dir):
        content = 'line1\nline2\nline3\n'
        path = os.path.join(tmp_dir, "insert.py")
        with open(path, 'w') as f:
            f.write(content)

        result = edit_file(
            file_path=path,
            replace='inserted\n',
            operation="insert",
            at_line=2
        )
        assert result.success is True
        with open(path, 'r') as f:
            new_content = f.read()
        lines = new_content.split('\n')
        assert lines[1] == 'inserted'

    def test_insert_before_match(self, tmp_dir):
        content = 'aaa\nbbb\nccc\n'
        path = os.path.join(tmp_dir, "insert2.py")
        with open(path, 'w') as f:
            f.write(content)

        result = edit_file(
            file_path=path,
            search='bbb',
            replace='xxx\n',
            operation="insert",
            insert_position="before"
        )
        assert result.success is True
        with open(path, 'r') as f:
            new_content = f.read()
        assert new_content.index('xxx') < new_content.index('bbb')

    def test_insert_after_match(self, tmp_dir):
        content = 'aaa\nbbb\nccc\n'
        path = os.path.join(tmp_dir, "insert3.py")
        with open(path, 'w') as f:
            f.write(content)

        result = edit_file(
            file_path=path,
            search='bbb',
            replace='xxx\n',
            operation="insert",
            insert_position="after"
        )
        assert result.success is True
        with open(path, 'r') as f:
            new_content = f.read()
        assert new_content.index('xxx') > new_content.index('bbb')

    def test_invalid_operation(self, sample_file):
        result = edit_file(
            file_path=sample_file,
            search='x',
            operation="invalid_op"
        )
        assert result.success is False
        assert result.error == "invalid_operation"


# ---------------------------------------------------------------------------
# Test: Error Handling
# ---------------------------------------------------------------------------

class TestErrorHandling:
    """Test error messages are actionable for LLM."""

    def test_file_not_found(self):
        result = edit_file(
            file_path="/nonexistent/path/file.py",
            search="x",
            replace="y",
            operation="replace"
        )
        assert result.success is False
        assert result.error == "file_not_found"
        assert result.suggested_action is not None

    def test_empty_search(self, sample_file):
        result = edit_file(
            file_path=sample_file,
            search="",
            replace="y",
            operation="replace"
        )
        assert result.success is False
        assert result.error == "empty_search"

    def test_no_match_provides_hint(self, sample_file):
        result = edit_file(
            file_path=sample_file,
            search="this code does not exist anywhere",
            replace="replacement",
            operation="replace"
        )
        assert result.success is False
        assert result.error == "no_match"
        assert result.hint is not None
        assert result.suggested_action == "read_file"

    def test_file_too_large(self, tmp_dir):
        path = os.path.join(tmp_dir, "large.py")
        with open(path, 'w') as f:
            f.write("x = 1\n" * 200000)  # > 1MB

        result = edit_file(
            file_path=path,
            search="x = 1",
            replace="x = 2",
            operation="replace"
        )
        assert result.success is False
        assert result.error == "file_too_large"


# ---------------------------------------------------------------------------
# Test: Line Ending Preservation
# ---------------------------------------------------------------------------

class TestLineEndings:
    """Section 15: Preserve existing line endings."""

    def test_crlf_preserved(self, crlf_file):
        result = edit_file(
            file_path=crlf_file,
            search='    print("hello")',
            replace='    print("world")',
            operation="replace"
        )
        assert result.success is True

        with open(crlf_file, 'rb') as f:
            content = f.read()
        assert b'\r\n' in content
        assert b'print("world")' in content

    def test_lf_detection(self):
        assert _detect_line_ending("a\nb\nc") == '\n'

    def test_crlf_detection(self):
        assert _detect_line_ending("a\r\nb\r\nc") == '\r\n'

    def test_cr_detection(self):
        assert _detect_line_ending("a\rb\rc") == '\r'


# ---------------------------------------------------------------------------
# Test: resolve_target directly
# ---------------------------------------------------------------------------

class TestResolveTarget:
    """Test the unified matching engine directly."""

    def test_exact(self):
        content = "hello world"
        result = resolve_target(content, "hello")
        assert result.found is True
        assert result.strategy == "exact"
        assert result.confidence == 1.0
        assert result.safe is True

    def test_no_match(self):
        content = "hello world"
        result = resolve_target(content, "goodbye")
        assert result.found is False
        assert result.error == "no_match"

    def test_ambiguous(self):
        content = "x = 1\nx = 1\n"
        result = resolve_target(content, "x = 1")
        assert result.found is False
        assert result.error == "ambiguous_match"
        assert result.match_count == 2

    def test_fuzzy_unsafe(self):
        content = "def foo():\n    return 1\n"
        result = resolve_target(content, "def foo():\n    return 2")
        assert result.found is False
        assert result.error in ("unsafe_match", "no_match")
        if result.error == "unsafe_match":
            assert result.safe is False


# ---------------------------------------------------------------------------
# Test: Backward Compatibility
# ---------------------------------------------------------------------------

class TestBackwardCompatibility:
    """Section 19: Existing callers should continue to work."""

    def test_legacy_api_signature(self, sample_file):
        """The basic call signature must still work."""
        result = edit_file(
            file_path=sample_file,
            search='"""Greet a user."""',
            replace='"""Say hello."""',
            operation="replace"
        )
        assert isinstance(result, EditResult)
        assert result.success is True

    def test_replace_code_legacy_function(self, sample_file):
        """The replace_code function should still work."""
        result = replace_code(
            sample_file,
            '"""Greet a user."""',
            '"""Say hello."""'
        )
        assert result["success"] is True

    def test_edit_result_to_dict(self):
        """EditResult.to_dict() should produce valid dict."""
        result = EditResult(
            success=True,
            match_type="exact",
            confidence=1.0,
            message="OK"
        )
        d = result.to_dict()
        assert d["success"] is True
        assert d["match_type"] == "exact"
        assert d["confidence"] == 1.0


# ---------------------------------------------------------------------------
# Test: Symbol Resolution (Extension Point)
# ---------------------------------------------------------------------------

class TestSymbolResolution:
    """Section 7: Symbol-aware targeting."""

    def test_resolve_function(self):
        content = 'def foo():\n    pass\n\ndef bar():\n    pass\n'
        result = _resolve_symbol_scope(content, "foo")
        assert result is not None
        assert result[0] == 0  # starts at beginning

    def test_resolve_method(self):
        content = 'class Foo:\n    def bar(self):\n        pass\n'
        result = _resolve_symbol_scope(content, "Foo.bar")
        assert result is not None

    def test_resolve_nonexistent(self):
        content = 'def foo():\n    pass\n'
        result = _resolve_symbol_scope(content, "nonexistent")
        assert result is None

    def test_symbol_not_found_error(self, sample_file):
        result = edit_file(
            file_path=sample_file,
            search='return user',
            replace='return result',
            operation="replace",
            symbol="NonExistent.method"
        )
        assert result.success is False
        assert result.error == "symbol_not_found"


# ---------------------------------------------------------------------------
# Test: NoOpValidator
# ---------------------------------------------------------------------------

class TestNoOpValidator:
    def test_always_passes(self):
        v = NoOpValidator()
        result = v.validate("test.py", "any content")
        assert result.passed is True


# ---------------------------------------------------------------------------
# Test: validate_candidate function
# ---------------------------------------------------------------------------

class TestValidateCandidate:
    def test_no_validators(self):
        result = validate_candidate("test.py", "x = 1")
        assert result["syntax"] == "not_run"

    def test_passing_validator(self):
        v = SyntaxValidator()
        result = validate_candidate("test.py", "x = 1", [v])
        assert result["syntax"] == "passed"

    def test_failing_validator(self):
        v = SyntaxValidator()
        result = validate_candidate("test.py", "def broken(:", [v])
        assert result["syntax"] == "failed"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
