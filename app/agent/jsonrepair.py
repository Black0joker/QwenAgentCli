"""
Python port of jsonrepair (v3.5.0)
Repairs invalid JSON documents.
"""

import re
import json
from typing import Callable, Optional


class JSONRepairError(Exception):
    def __init__(self, message: str, position: int):
        super().__init__(f"{message} at position {position}")
        self.position = position


# Character codes
CODE_COMMA = ord(',')
CODE_OPENING_BRACE = ord('{')
CODE_CLOSING_BRACE = ord('}')
CODE_OPENING_BRACKET = ord('[')
CODE_CLOSING_BRACKET = ord(']')
CODE_COLON = ord(':')
CODE_SLASH = ord('/')
CODE_ASTERISK = ord('*')
CODE_NEWLINE = ord('\n')
CODE_BACKSLASH = ord('\\')
CODE_DOUBLE_QUOTE = ord('"')
CODE_PLUS = ord('+')
CODE_MINUS = ord('-')
CODE_DOT = ord('.')
CODE_LOWERCASE_E = ord('e')
CODE_UPPERCASE_E = ord('E')
CODE_OPEN_PARENTHESIS = ord('(')
CODE_CLOSE_PARENTHESIS = ord(')')
CODE_SEMICOLON = ord(';')
CODE_BACKTICK = ord('`')

CONTROL_CHARACTERS = {
    '\b': '\\b',
    '\f': '\\f',
    '\n': '\\n',
    '\r': '\\r',
    '\t': '\\t'
}

ESCAPE_CHARACTERS = {
    '"': '"',
    '\\': '\\',
    '/': '/',
    'b': '\b',
    'f': '\f',
    'n': '\n',
    'r': '\r',
    't': '\t'
}


def is_whitespace(code: int) -> bool:
    return code == 32 or code == 9 or code == 10 or code == 13


def is_special_whitespace(code: int) -> bool:
    return (0 <= code <= 31 and code not in (9, 10, 13)) or code == 160


def is_quote(code: int) -> bool:
    return is_double_quote(code) or is_single_quote(code) or is_single_quote_like(code) or is_double_quote_like(code)


def is_double_quote(code: int) -> bool:
    return code == CODE_DOUBLE_QUOTE


def is_single_quote(code: int) -> bool:
    return code == 39  # '


def is_single_quote_like(code: int) -> bool:
    return code in (8216, 8217)  # ‘ ’


def is_double_quote_like(code: int) -> bool:
    return code in (8220, 8221)  # “ ”


def is_start_of_value(char: str) -> bool:
    if not char:
        return False
    c = ord(char)
    return (
        is_quote(c)
        or char in '{[tfn'
        or char.isdigit()
        or char == '-'
        or is_uppercase(c)
    )


def is_uppercase(code: int) -> bool:
    return 65 <= code <= 90


def ends_with_comma_or_newline(text: str) -> bool:
    if not text:
        return False
    # Check from the end, skipping only spaces and tabs (not newlines)
    i = len(text) - 1
    while i >= 0 and text[i] in (' ', '\t'):
        i -= 1
    if i < 0:
        return False
    return text[i] == ',' or text[i] == '\n'


def insert_before_last_whitespace(text: str, insertion: str) -> str:
    stripped = text.rstrip()
    whitespace = text[len(stripped):]
    return stripped + insertion + whitespace


def strip_last_occurrence(text: str, char: str, strip_before_ws: bool = False) -> str:
    idx = text.rfind(char)
    if idx == -1:
        return text
    if strip_before_ws:
        # find start of whitespace before the char
        ws_start = idx
        while ws_start > 0 and is_whitespace(ord(text[ws_start - 1])):
            ws_start -= 1
        return text[:ws_start] + text[idx + 1:]
    return text[:idx] + text[idx + 1:]


def remove_at_index(text: str, index: int, count: int) -> str:
    return text[:index] + text[index + count:]


def is_markdown_fence_character(code: int) -> bool:
    return code == CODE_BACKTICK


def is_delimiter(char: str) -> bool:
    if not char:
        return True
    c = ord(char)
    return c in (
        CODE_COMMA, CODE_OPENING_BRACE, CODE_CLOSING_BRACE,
        CODE_OPENING_BRACKET, CODE_CLOSING_BRACKET, CODE_COLON,
        CODE_SEMICOLON
    ) or is_whitespace(c)


def is_hex(code: int) -> bool:
    return (48 <= code <= 57) or (65 <= code <= 70) or (97 <= code <= 102)


def is_digit(code: int) -> bool:
    return 48 <= code <= 57


def is_control_character(code: int) -> bool:
    return 0 <= code <= 31


def is_valid_string_character(code: int) -> bool:
    return code >= 32


def next_non_whitespace_character(text: str, start: int) -> str:
    i = start
    while i < len(text) and is_whitespace(ord(text[i])):
        i += 1
    if i < len(text):
        return text[i]
    return ''


def at_end_of_block_comment(text: str, i: int) -> bool:
    return i + 1 < len(text) and text[i] == '*' and text[i + 1] == '/'


def _extract_json_from_markdown(text: str) -> str:
    """Extract JSON content from markdown code fences if present."""
    import re as _re
    stripped = text.strip()
    # Match ```json ... ``` or ``` ... ``` patterns
    # Use greedy (.*) to match the LAST closing fence, avoiding false matches
    # on ``` sequences that appear inside JSON string values (e.g. markdown code blocks)
    match = _re.search(r'```(?:json)?\s*\n(.*)\n\s*```', stripped, _re.DOTALL)
    if match:
        return match.group(1).strip()
    # Opening fence with no closing fence (truncated input)
    match = _re.match(r'```(?:json)?\s*\n(.*)', stripped, _re.DOTALL)
    if match:
        return match.group(1).strip()
    # Closing fence only (no opening fence) - remove trailing fence
    match = _re.search(r'\n\s*```\s*$', stripped)
    if match:
        return stripped[:match.start()]
    return text


def jsonrepair(text: str) -> str:
    """Repair a string containing an invalid JSON document."""
    # Strip markdown code fences and leading/trailing non-JSON text
    text = _extract_json_from_markdown(text)
    i = 0
    output = ''
    length = len(text)

    def char_code(index: int) -> int:
        if 0 <= index < length:
            return ord(text[index])
        return -1

    def current_char() -> str:
        if 0 <= i < length:
            return text[i]
        return ''

    def got() -> str:
        if i < length:
            return f"but got '{text[i]}'"
        return 'but reached end of input'

    def throw_invalid_character(ch: str):
        raise JSONRepairError(f'Invalid character {json.dumps(ch)}', i)

    def throw_unexpected_character():
        raise JSONRepairError(f'Unexpected character {json.dumps(text[i])}', i)

    def throw_unexpected_end():
        raise JSONRepairError('Unexpected end of json string', length)

    def throw_object_key_expected():
        raise JSONRepairError('Object key expected', i)

    def throw_colon_expected():
        raise JSONRepairError('Colon expected', i)

    def throw_invalid_unicode_character():
        chars = text[i:i+6]
        raise JSONRepairError(f'Invalid unicode character "{chars}"', i)

    def parse_value() -> bool:
        nonlocal i, output
        parse_whitespace_and_skip_comments()
        processed = (
            parse_object() or parse_array() or parse_string() or
            parse_number() or parse_keywords() or parse_unquoted_string()
        )
        parse_whitespace_and_skip_comments()
        return processed

    def parse_whitespace_and_skip_comments() -> bool:
        nonlocal i
        start = i
        changed = parse_whitespace()
        while True:
            changed = parse_comment()
            if changed:
                changed = parse_whitespace()
            else:
                break
        return i > start

    def parse_whitespace() -> bool:
        nonlocal i, output
        whitespace = ''
        while True:
            code = char_code(i)
            normal = is_whitespace(code)
            special = is_special_whitespace(code)
            if normal or special:
                if normal:
                    whitespace += text[i]
                else:
                    whitespace += ' '
                i += 1
            else:
                break
        if whitespace:
            output += whitespace
            return True
        return False

    def parse_comment() -> bool:
        nonlocal i
        if char_code(i) == CODE_SLASH and char_code(i + 1) == CODE_ASTERISK:
            while i < length and not at_end_of_block_comment(text, i):
                i += 1
            i += 2
            return True
        if char_code(i) == CODE_SLASH and char_code(i + 1) == CODE_SLASH:
            while i < length and char_code(i) != CODE_NEWLINE:
                i += 1
            return True
        return False

    def parse_character(code: int) -> bool:
        nonlocal i, output
        if char_code(i) == code:
            output += text[i]
            i += 1
            return True
        return False

    def skip_character(code: int) -> bool:
        nonlocal i
        if char_code(i) == code:
            i += 1
            return True
        return False

    def skip_escape_character() -> bool:
        return skip_character(CODE_BACKSLASH)

    def parse_object() -> bool:
        nonlocal i, output
        if char_code(i) != CODE_OPENING_BRACE:
            return False
        output += '{'
        i += 1
        parse_whitespace_and_skip_comments()
        initial = True
        while i < length and char_code(i) != CODE_CLOSING_BRACE:
            processed_comma = False
            if not initial:
                processed_comma = parse_character(CODE_COMMA)
                if not processed_comma:
                    output = insert_before_last_whitespace(output, ',')
                parse_whitespace_and_skip_comments()
            else:
                processed_comma = True
                initial = False

            processed_key = parse_string() or parse_unquoted_string()
            if not processed_key:
                cc = char_code(i)
                if cc in (CODE_CLOSING_BRACE, CODE_OPENING_BRACE, CODE_CLOSING_BRACKET, CODE_OPENING_BRACKET) or i >= length:
                    output = strip_last_occurrence(output, ',')
                    break
                else:
                    # Skip unexpected character in object key position and retry
                    i += 1
                    continue

            parse_whitespace_and_skip_comments()
            processed_colon = parse_character(CODE_COLON)
            truncated = i >= length
            if not processed_colon:
                if is_start_of_value(current_char()) or truncated:
                    output = insert_before_last_whitespace(output, ':')
                else:
                    # Skip unexpected character where colon was expected and retry
                    i += 1
                    continue

            processed_value = parse_value()
            if not processed_value:
                if processed_colon or truncated:
                    output += 'null'
                else:
                    throw_colon_expected()

        if char_code(i) == CODE_CLOSING_BRACE:
            output += '}'
            i += 1
        else:
            output = insert_before_last_whitespace(output, '}')
        return True

    def parse_array() -> bool:
        nonlocal i, output
        if char_code(i) != CODE_OPENING_BRACKET:
            return False
        output += '['
        i += 1
        parse_whitespace_and_skip_comments()
        initial = True
        while i < length and char_code(i) != CODE_CLOSING_BRACKET:
            if not initial:
                processed_comma = parse_character(CODE_COMMA)
                if not processed_comma:
                    output = insert_before_last_whitespace(output, ',')
            else:
                initial = False

            processed_value = parse_value()
            if not processed_value:
                output = strip_last_occurrence(output, ',')
                break

        if char_code(i) == CODE_CLOSING_BRACKET:
            output += ']'
            i += 1
        else:
            output = insert_before_last_whitespace(output, ']')
        return True

    def parse_newline_delimited_json():
        nonlocal i, output
        initial = True
        processed_value = True
        while processed_value:
            if not initial:
                processed_comma = parse_character(CODE_COMMA)
                if not processed_comma:
                    output = insert_before_last_whitespace(output, ',')
            else:
                initial = False
            processed_value = parse_value()
        if not processed_value:
            output = strip_last_occurrence(output, ',')
        output = f'[\n{output}\n]'

    def parse_string(stop_at_delimiter: bool = False) -> bool:
        nonlocal i, output
        skip_escape_chars = char_code(i) == CODE_BACKSLASH
        if skip_escape_chars:
            i += 1
            skip_escape_chars = True

        if not is_quote(char_code(i)):
            return False

        cc = char_code(i)
        if is_double_quote(cc):
            is_end_quote_fn = lambda c: is_double_quote(c)
        elif is_single_quote(cc):
            is_end_quote_fn = lambda c: is_single_quote(c)
        elif is_single_quote_like(cc):
            is_end_quote_fn = lambda c: is_single_quote_like(c)
        else:
            is_end_quote_fn = lambda c: is_double_quote_like(c)

        i_before = i
        s = '"'
        i += 1

        def is_end_of_string(idx: int) -> bool:
            if stop_at_delimiter:
                # In stop_at_delimiter mode, only stop at EOF.
                # Structural delimiters like , } ] can appear inside string
                # content, so we must not stop at them. The quote-handling
                # logic inside the loop determines the real end of string.
                return idx >= length
            return is_end_quote_fn(char_code(idx))

        while i < length and not is_end_of_string(i):
            if stop_at_delimiter and is_end_quote_fn(char_code(i)):
                # In stop_at_delimiter mode, an unescaped quote that is NOT
                # followed by a structural delimiter/EOF should be treated as
                # inner content, not as a string terminator.
                j = i + 1
                while j < length and is_whitespace(char_code(j)):
                    j += 1
                next_after = char_code(j) if j < length else -1
                if next_after in (
                    CODE_COMMA, CODE_CLOSING_BRACE,
                    CODE_CLOSING_BRACKET, CODE_COLON, -1
                ):
                    # This IS a valid end quote; stop the string here
                    break
                else:
                    # Not a valid end quote; escape it and continue
                    s += '\\' + text[i]
                    i += 1
                    continue
            if char_code(i) == CODE_BACKSLASH:
                ch = text[i + 1] if i + 1 < length else ''
                escape_char = ESCAPE_CHARACTERS.get(ch)
                if escape_char is not None:
                    s += text[i:i+2]
                    i += 2
                elif ch == 'u':
                    j = 2
                    while j < 6 and i + j < length and is_hex(char_code(i + j)):
                        j += 1
                    if j == 6:
                        s += text[i:i+6]
                        i += 6
                    elif i + j >= length:
                        i = length
                    else:
                        throw_invalid_unicode_character()
                else:
                    if is_single_quote(ord(ch)) or is_single_quote_like(ord(ch)):
                        # Escaped single quote inside single-quoted string:
                        # output just the quote (no backslash needed in double-quoted JSON)
                        s += ch
                    elif is_double_quote_like(ord(ch)):
                        # Escaped curly double quote: output as regular escaped double quote
                        s += '\\"'
                    elif is_quote(ord(ch)) or ch == '\\' or ch in ('b', 'f', 'n', 'r', 't', 'u', '/'):
                        s += text[i:i+2]
                    else:
                        s += '\\\\' + ch
                    i += 2
            else:
                ch = text[i]
                code = char_code(i)
                if code == CODE_DOUBLE_QUOTE and not (stop_at_delimiter and is_end_quote_fn(code)):
                    # Unescaped double quote inside string.
                    # Heuristic: look ahead to determine if this is an inner quote
                    # or the real end quote.
                    j = i + 1
                    while j < length and char_code(j) != CODE_DOUBLE_QUOTE:
                        j += 1
                    if j < length:
                        next_j = j + 1
                        while next_j < length and is_whitespace(char_code(next_j)):
                            next_j += 1
                        after_next = char_code(next_j) if next_j < length else -1

                        if next_j < length and char_code(next_j) == CODE_DOUBLE_QUOTE:
                            # Adjacent quotes (""): check after the second one
                            k = next_j + 1
                            while k < length and is_whitespace(char_code(k)):
                                k += 1
                            after_second = char_code(k) if k < length else -1
                            if after_second in (
                                CODE_COMMA, CODE_CLOSING_BRACE,
                                CODE_CLOSING_BRACKET, CODE_COLON, -1
                            ):
                                s += '\\' + ch
                                i += 1
                            else:
                                break
                        elif after_next == CODE_PLUS:
                            # String concatenation: current quote is the real end
                            break
                        elif after_next in (
                            CODE_COMMA, CODE_CLOSING_BRACE,
                            CODE_CLOSING_BRACKET, CODE_COLON, -1
                        ):
                            if j > i + 1:
                                s += '\\' + ch
                                i += 1
                            else:
                                break
                        else:
                            break
                    else:
                        break
                elif is_control_character(code):
                    s += CONTROL_CHARACTERS.get(ch, ch)
                    i += 1
                else:
                    if not is_valid_string_character(code):
                        throw_invalid_character(ch)
                    s += ch
                    i += 1

            if skip_escape_chars:
                skip_escape_character()

        has_end_quote = is_quote(char_code(i))
        next_nws = next_non_whitespace_character(text, i + 1) if has_end_quote else ''
        valid = has_end_quote and (
            i + 1 >= length
            or next_nws in (',', '}', ']', ':')
            or next_nws == '+'  # string concatenation is valid termination
        )
        if not valid and not stop_at_delimiter:
            i = i_before
            return parse_string(True)

        if has_end_quote:
            s += '"'
            i += 1
        else:
            s = insert_before_last_whitespace(s, '"')

        output += s
        parse_concatenated_string()
        return True

    def parse_concatenated_string() -> bool:
        nonlocal i, output
        processed = False
        parse_whitespace_and_skip_comments()
        while char_code(i) == CODE_PLUS:
            processed = True
            i += 1
            parse_whitespace_and_skip_comments()
            # Remove the closing quote of the previous string
            # Use rstrip to handle trailing whitespace correctly
            stripped = output.rstrip()
            trailing_ws = output[len(stripped):]
            if stripped.endswith('"'):
                output = stripped[:-1]
            else:
                output = strip_last_occurrence(output, '"', False)
            start = len(output)
            parsed_str = parse_string()
            if parsed_str:
                # Remove the opening quote added by parse_string to merge contents
                if start < len(output) and output[start] == '"':
                    output = output[:start] + output[start + 1:]
            else:
                output = insert_before_last_whitespace(output, '"')
        return processed

    def parse_number() -> bool:
        nonlocal i, output
        start = i
        if char_code(i) == CODE_MINUS:
            i += 1
            if expect_digit_or_repair(start):
                return True

        while is_digit(char_code(i)):
            i += 1

        if char_code(i) == CODE_DOT:
            i += 1
            if expect_digit_or_repair(start):
                return True
            while is_digit(char_code(i)):
                i += 1

        if char_code(i) in (CODE_LOWERCASE_E, CODE_UPPERCASE_E):
            i += 1
            if char_code(i) in (CODE_MINUS, CODE_PLUS):
                i += 1
            if expect_digit_or_repair(start):
                return True
            while is_digit(char_code(i)):
                i += 1

        if i > start:
            num = text[start:i]
            has_invalid_leading_zero = bool(re.match(r'^0\d', num))
            output += f'"{num}"' if has_invalid_leading_zero else num
            return True
        return False

    def parse_keywords() -> bool:
        return (
            parse_keyword('true', 'true') or
            parse_keyword('false', 'false') or
            parse_keyword('null', 'null') or
            parse_keyword('True', 'true') or
            parse_keyword('False', 'false') or
            parse_keyword('None', 'null')
        )

    def parse_keyword(name: str, value: str) -> bool:
        nonlocal i, output
        if text[i:i+len(name)] == name:
            output += value
            i += len(name)
            return True
        return False

    def parse_unquoted_string() -> bool:
        nonlocal i, output
        start = i
        while i < length and not is_delimiter(text[i]):
            i += 1
        if i > start:
            if char_code(i) == CODE_OPEN_PARENTHESIS:
                i += 1
                parse_value()
                if char_code(i) == CODE_CLOSE_PARENTHESIS:
                    i += 1
                    if char_code(i) == CODE_SEMICOLON:
                        i += 1
                return True
            else:
                while i > 0 and is_whitespace(char_code(i - 1)):
                    i -= 1
                symbol = text[start:i]
                output += 'null' if symbol == 'undefined' else json.dumps(symbol)
                if char_code(i) == CODE_DOUBLE_QUOTE:
                    i += 1
                return True
        return False

    def expect_digit(start: int):
        if not is_digit(char_code(i)):
            num_so_far = text[start:i]
            raise JSONRepairError(f"Invalid number '{num_so_far}', expecting a digit {got()}", i)

    def expect_digit_or_repair(start: int) -> bool:
        nonlocal i, output
        if i >= length:
            output += text[start:i] + '0'
            return True
        elif not is_digit(char_code(i)):
            # Invalid number; backtrack so parse_unquoted_string can handle it
            chars_consumed = i - start
            i = start
            if chars_consumed > 0 and len(output) >= chars_consumed:
                output = output[:-chars_consumed]
            return False
        else:
            return False

    # Main execution
    processed = parse_value()
    if not processed:
        throw_unexpected_end()

    processed_comma = parse_character(CODE_COMMA)
    if processed_comma:
        parse_whitespace_and_skip_comments()

    if is_start_of_value(current_char()) and ends_with_comma_or_newline(output):
        if not processed_comma:
            output = insert_before_last_whitespace(output, ',')
        parse_newline_delimited_json()
    elif processed_comma:
        output = strip_last_occurrence(output, ',')

    while char_code(i) in (CODE_CLOSING_BRACE, CODE_CLOSING_BRACKET):
        i += 1
        parse_whitespace_and_skip_comments()

    if i >= length:
        return output

    # Skip trailing markdown code fence if present
    parse_whitespace_and_skip_comments()
    if i + 2 < length and text[i:i+3] == '```':
        i += 3
        while i < length:
            i += 1
        return output

    # Trailing content after valid JSON; skip it gracefully
    while i < length:
        i += 1
    return output


def repair_json_text(text: str) -> str:
    """Repair JSON text and validate the result.

    Raises JSONRepairError if the input cannot be repaired, or
    json.JSONDecodeError if the repaired output is still invalid.
    """
    repaired = jsonrepair(text)
    json.loads(repaired)  # validation: result must be valid JSON
    return repaired


def main() -> None:
    """Command-line entry point: repair a JSON file."""
    import sys
    import argparse

    parser = argparse.ArgumentParser(
        prog='jsonrepair',
        description='Repair invalid JSON documents.'
    )
    parser.add_argument('file', help='Path to the JSON file to repair')
    parser.add_argument('-o', '--output',
                        help='Write repaired JSON to this file instead of stdout')
    parser.add_argument('-i', '--in-place', action='store_true',
                        help='Overwrite the input file with the repaired JSON')
    args = parser.parse_args()

    try:
        with open(args.file, 'r', encoding='utf-8') as f:
            text = f.read()
    except OSError as e:
        print(f'Error reading {args.file}: {e}', file=sys.stderr)
        sys.exit(1)

    try:
        repaired = repair_json_text(text)
    except JSONRepairError as e:
        print(f'Error: {e}', file=sys.stderr)
        sys.exit(1)
    except json.JSONDecodeError as e:
        print(f'Repair produced invalid JSON: {e}', file=sys.stderr)
        sys.exit(1)

    if args.in_place:
        target = args.file
    elif args.output:
        target = args.output
    else:
        target = None

    if target:
        try:
            with open(target, 'w', encoding='utf-8') as f:
                f.write(repaired)
                if not repaired.endswith('\n'):
                    f.write('\n')
        except OSError as e:
            print(f'Error writing {target}: {e}', file=sys.stderr)
            sys.exit(1)
        print(f'Repaired JSON written to {target}')
    else:
        print(repaired)


def validate_repair() -> bool:
    """Validate that jsonrepair produces valid JSON for the test input."""
    test_text = '{\n  "key": "value with \\"quotes\" and \\n newlines"\n}\n```'
    try:
        result = jsonrepair(test_text)
        json.loads(result)
        return True
    except (JSONRepairError, json.JSONDecodeError):
        return False

