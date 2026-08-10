# Task: Make the AI Coding Agent's `edit_file` Tool Safe and Robust

You are working on an AI coding agent that edits source-code files based on LLM-generated `search` and `replace` blocks.

The current implementation is provided in the attached `Pasted code.py` file.

Your job is to **analyze the existing implementation and refactor it to safely handle imperfect LLM-generated code**, especially when the LLM produces:

* Different indentation
* Different tabs/spaces
* Different whitespace
* Different operator spacing
* Slight formatting differences
* Slightly incomplete or inaccurate search blocks
* Search blocks that are semantically similar but not actually the intended code
* Replacement code with incorrect indentation
* Replacement code that would syntactically or structurally damage the file

The most important requirement is:

> **Never silently modify the wrong part of a source file.**

The editing system must prefer rejecting an edit over making an unsafe edit.

---

## 1. First analyze the existing implementation

Before changing code, inspect the entire existing `Pasted code.py`.

Understand and preserve the useful functionality already implemented, including:

* Exact matching
* Indentation-normalized matching
* Operator-spacing normalization
* Ambiguous-match detection
* Line-ending preservation
* Atomic writes
* File-size protection
* Dry-run mode
* Structured `EditResult`
* Preview/context information
* Existing operations:

  * `replace`
  * `insert`
  * `delete`
  * `create`
  * `append`

Do not rewrite the whole system unnecessarily.

Improve the existing architecture incrementally.

---

# 2. Fundamental safety rule

Change the matching architecture from:

```text
find something similar
        ↓
modify file
```

to:

```text
find candidate
        ↓
evaluate confidence/evidence
        ↓
validate target
        ↓
construct candidate file
        ↓
validate candidate
        ↓
apply edit
```

The matcher must NEVER assume that a fuzzy similarity score means that the match is semantically correct.

---

# 3. Disable automatic fuzzy editing

The current implementation has a fuzzy matching layer using `difflib.SequenceMatcher`.

The current behavior allows a sufficiently high fuzzy score to become an actual edit target.

Change this behavior.

Fuzzy matching must become:

```text
candidate discovery only
```

and must NOT automatically modify the file.

For example, if fuzzy matching finds:

```json
{
    "confidence": 0.93,
    "start_line": 120,
    "end_line": 128
}
```

but no stronger evidence exists, return something like:

```json
{
    "success": false,
    "error": "unsafe_match",
    "match_type": "fuzzy",
    "confidence": 0.93,
    "candidates": [
        {
            "start_line": 120,
            "end_line": 128,
            "confidence": 0.93
        }
    ],
    "hint": "Fuzzy matching found a possible target, but the match is not safe enough for automatic editing."
}
```

The LLM should then be able to inspect the file and retry with better context.

---

# 4. Use layered matching

Implement a conservative matching hierarchy.

Recommended order:

```text
Layer 1: Exact match
        ↓
Layer 2: Line-ending normalization
        ↓
Layer 3: Indentation normalization
        ↓
Layer 4: Whitespace normalization
        ↓
Layer 5: Operator-spacing normalization
        ↓
Layer 6: Structural/language-aware matching if available
        ↓
Layer 7: Fuzzy candidate discovery
```

Each layer should produce structured evidence.

For example:

```python
@dataclass
class MatchResult:
    found: bool
    start: int | None
    end: int | None
    strategy: str
    confidence: float
    match_count: int
    safe: bool
    candidates: list
    evidence: dict
```

Do not rely only on a single floating-point similarity score.

---

# 5. Ambiguous matches must always fail

If multiple possible targets exist:

```text
candidate A
candidate B
candidate C
```

never choose one merely because it has a slightly higher fuzzy score.

Return:

```json
{
    "success": false,
    "error": "ambiguous_match",
    "match_count": 3
}
```

Include useful candidate information:

```json
{
    "candidates": [
        {
            "start_line": 42,
            "end_line": 47,
            "confidence": 0.98
        },
        {
            "start_line": 120,
            "end_line": 125,
            "confidence": 0.96
        }
    ]
}
```

The LLM can then provide more surrounding context.

---

# 6. Add contextual matching

Extend the edit request so that it can optionally contain:

```json
{
    "search": "...",
    "replace": "...",
    "context_before": "...",
    "context_after": "..."
}
```

Use context to disambiguate repeated code.

Example:

```text
context_before
        ↓
target code
        ↓
context_after
```

Context should increase confidence only when it actually matches the file.

Do not use context as an excuse to perform fuzzy semantic matching.

---

# 7. Support symbol-aware targeting

If practical for the current architecture, allow an edit request to specify a symbol:

```json
{
    "file": "services/user.py",
    "symbol": "UserService.create_user",
    "search": "return user",
    "replace": "return created_user"
}
```

The system should first resolve the symbol and then search inside that scope.

This prevents:

```python
return user
```

from accidentally matching another function in the same file.

Design this as an optional feature. Do not break existing calls that only provide `search`.

---

# 8. Correct replacement indentation

This is critical.

The LLM may send:

```python
if user:
    return user
```

while the actual location requires:

```python
        if user:
            return user
```

The edit engine must preserve the relative indentation structure of the replacement while adapting it to the target location.

Implement a safe re-indentation mechanism:

1. Determine the base indentation of the target.
2. Determine the minimum indentation of the replacement block.
3. Treat that minimum indentation as the replacement's base.
4. Shift all replacement lines by the required target indentation.
5. Preserve relative indentation between lines.
6. Preserve blank lines.
7. Support both tabs and spaces carefully.
8. Do not blindly replace all tabs with spaces unless explicitly configured.

Example:

LLM replacement:

```python
if user:
    if user.active:
        return user
```

Target indentation:

```text
8 spaces
```

Result:

```python
        if user:
            if user.active:
                return user
```

---

# 9. Never normalize strings or comments incorrectly

Whitespace/operator normalization must not alter string literals.

For example:

```python
message = "a = b"
```

must not become:

```python
message = "a = b"
```

with the string content modified.

Likewise:

```python
pattern = r"\s*=\s*"
```

must remain semantically identical.

Be especially careful with:

* Strings
* Raw strings
* Triple-quoted strings
* f-strings
* Comments
* Regular expressions
* Escaped quotes

If regex-based normalization becomes unsafe for a particular construct, prefer rejecting the normalization instead of guessing.

---

# 10. Introduce an edit-plan stage

Separate matching from modification.

Implement a conceptual pipeline like:

```python
match = resolve_target(...)
```

then:

```python
plan = create_edit_plan(
    content,
    match,
    replacement
)
```

then:

```python
candidate = apply_plan_in_memory(plan)
```

then:

```python
validation = validate_candidate(candidate)
```

and only then:

```python
commit(plan)
```

Do not write to disk before validation passes.

---

# 11. Generate a diff before committing

Before modifying the real file, calculate the actual diff.

The result should make it possible to see:

```diff
 class UserService:
     def create_user(self, data):
         user = User(data)

-        return None
+        await self.repository.add(user)
+        return user
```

The `EditResult` should expose enough information for the LLM/orchestrator to understand:

* File
* Start line
* End line
* Match strategy
* Confidence
* Number of added lines
* Number of removed lines
* Preview before
* Preview after
* Validation status

---

# 12. Add candidate validation

A successful text replacement is NOT equivalent to successful code modification.

Introduce validation stages.

At minimum:

```text
candidate generated
        ↓
basic integrity validation
        ↓
language syntax validation if available
        ↓
optional formatter/linter
        ↓
optional tests
```

The edit tool itself should not assume that every project has the same language.

Design a pluggable validation interface.

For example:

```python
class CodeValidator(Protocol):
    def validate(
        self,
        file_path: str,
        content: str
    ) -> ValidationResult:
        ...
```

Then allow language-specific validators later.

Do not hard-code Python-only behavior into the core editing engine.

---

# 13. Separate edit success from validation success

Do NOT treat:

```python
success=True
```

as meaning:

> The code is correct.

Instead distinguish:

```text
edit_applied
validation_passed
tests_passed
```

For example:

```json
{
    "success": true,
    "edit_applied": true,
    "validation": {
        "syntax": "passed",
        "lint": "not_run",
        "tests": "not_run"
    }
}
```

If validation fails:

```json
{
    "success": false,
    "edit_applied": false,
    "error": "validation_failed"
}
```

---

# 14. Transactional editing

The edit process should be:

```text
read original
      ↓
create candidate in memory
      ↓
validate candidate
      ↓
create backup/snapshot if necessary
      ↓
write atomically
      ↓
optionally re-read
      ↓
return result
```

If post-write validation is used and it fails:

```text
rollback
```

Preserve the existing atomic-write behavior.

---

# 15. Preserve existing line endings

The existing implementation already attempts to preserve:

```text
LF
CRLF
CR
```

Keep this functionality.

All matching can happen on normalized LF content, but the final file should preserve the original line-ending style.

---

# 16. Improve the error messages for an LLM

The editing tool is being consumed by another LLM.

Errors should therefore be actionable.

Bad:

```json
{
    "error": "no_match"
}
```

Better:

```json
{
    "success": false,
    "error": "no_match",
    "message": "The requested code block could not be uniquely located.",
    "hint": "Read the target file and provide more surrounding context.",
    "suggested_action": "read_file"
}
```

For ambiguous matches:

```json
{
    "success": false,
    "error": "ambiguous_match",
    "hint": "Provide context_before/context_after or specify the containing symbol.",
    "candidates": [...]
}
```

For unsafe fuzzy matching:

```json
{
    "success": false,
    "error": "unsafe_match",
    "hint": "A fuzzy candidate exists, but automatic modification is disabled for fuzzy-only matches.",
    "suggested_action": "read_file"
}
```

---

# 17. Do not over-engineer the first implementation

Implement the solution in stages.

## Phase 1

Improve the current implementation:

* Keep exact matching.
* Keep indentation normalization.
* Improve whitespace handling.
* Improve replacement re-indentation.
* Keep ambiguity detection.
* Disable automatic fuzzy modification.
* Return fuzzy candidates instead.

## Phase 2

Add:

* Context before/after.
* Better match evidence.
* Edit plans.
* Candidate diff.

## Phase 3

Add:

* Language-aware structural matching.
* Symbol-aware targeting.
* Pluggable syntax validators.

## Phase 4

Add:

* Formatter/linter integration.
* Test execution.
* Transactional rollback after validation/test failures.

Do not implement every advanced feature if it makes the current tool unnecessarily complicated. Build clean extension points.

---

# 18. Important safety rules

The following rules are mandatory:

### Rule 1

Never modify a file when the target is ambiguous.

### Rule 2

Never automatically edit based only on fuzzy similarity.

### Rule 3

Never silently choose between multiple possible matches.

### Rule 4

Never change content outside the resolved target region.

### Rule 5

Never modify string literal contents during normalization.

### Rule 6

Never destroy the original relative indentation of replacement code.

### Rule 7

Never write a candidate to disk before the edit plan is validated.

### Rule 8

Never report an edit as code-correct merely because the text replacement succeeded.

### Rule 9

Prefer:

```text
safe failure
```

over:

```text
unsafe success
```

---

# 19. Backward compatibility

Existing callers should continue to work.

Do not unnecessarily change:

```python
edit_file(
    file_path,
    search,
    replace,
    operation="replace"
)
```

Existing operations must continue working.

If new parameters are added, make them optional.

For example:

```python
def edit_file(
    file_path: str,
    search: str | None = None,
    replace: str | None = None,
    operation: str = "replace",
    insert_position: str = "after",
    at_line: int | None = None,
    context_before: str | None = None,
    context_after: str | None = None,
    symbol: str | None = None,
    dry_run: bool = False,
    ...
):
```

Do not break the existing API unnecessarily.

---

# 20. Testing requirements

Create comprehensive tests for at least these cases.

### Exact match

```text
LLM search == file
→ exact match
→ edit succeeds
```

### Different indentation

```text
LLM:
if x:
    foo()

File:
        if x:
            foo()

→ match succeeds
→ replacement gets correct indentation
```

### Tabs vs spaces

```text
LLM uses spaces
File uses tabs

→ safe matching
→ original indentation style preserved
```

### Operator spacing

```text
x=1
```

vs:

```text
x = 1
```

→ safe matching

### Multiple identical matches

```text
return user
```

appears three times.

→ reject as ambiguous.

### Fuzzy-only match

Similar but not identical code.

→ DO NOT modify automatically.

### Wrong fuzzy candidate

Similar code exists but is not the intended target.

→ DO NOT modify.

### Strings containing operators

```python
message = "x = y"
```

→ normalization must not alter the string.

### Replacement indentation

Verify nested replacement blocks are correctly indented.

### Syntax-breaking replacement

If validation is enabled and the candidate is syntactically invalid:

```text
→ reject
→ original file remains unchanged
```

### Successful validation

```text
→ candidate accepted
→ file written atomically
```

### Rollback

If post-edit validation/test fails:

```text
→ original file restored
```

---

# 21. Do not merely explain the solution

Actually modify the existing implementation.

After making the changes:

1. Run the tests.
2. Add tests for the new behavior.
3. Test edge cases.
4. Inspect the resulting diff.
5. Fix regressions.
6. Ensure existing functionality still works.
7. Give me a concise summary of:

   * What changed
   * Why it is safer
   * What matching strategies now exist
   * What fuzzy matching does now
   * How indentation is handled
   * How validation works
   * Which tests were added
   * Any limitations that remain

The final implementation should be production-oriented and conservative.

The core philosophy is:

> **An AI coding agent should fail safely rather than successfully corrupt the user's code.**
