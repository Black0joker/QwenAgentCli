import json
from pathlib import Path
import sys
from typing import Generator

from app.agent.logger import Logger
from app.agent.jsonrepair import jsonrepair, JSONRepairError


if getattr(sys, 'frozen', False):
    _BASE = Path(sys.executable).parent
else:
    _BASE = Path(__file__).parent.parent.parent

def parse_json_block(s: str) -> str:
    """Extract content between ```json and ```, removing markers and surrounding chars."""
    start = s.find('```json')
    if start == -1:
        return s
    content_start = start + 7
    end = s.rfind('```', content_start)
    if end == -1:
        return s[content_start:].strip()
    return s[content_start:end].strip()

def _looks_like_limit_notice(text: str) -> bool:
    """True when the assistant's finished-answer text is a daily-limit notice.

    The Qwen API reports "You've reached today's <model> limit..." as a normal
    SSE answer (phase=answer, status=finished) instead of an error envelope,
    with ``extra.update_member`` set. Detect it by flag or by text so the
    wrapper can surface a real error instead of retrying forever.
    """
    t = (text or "").lower()
    return ("reached today's" in t and "limit" in t) or "upgrade your membership" in t


class _StreamLogBuffer:
    """Buffered writer for SSE stream logs.

    Opens the log file lazily (on first write) and accumulates lines in an
    in-memory buffer, flushing only every FLUSH_EVERY lines instead of
    opening/closing the file on every single SSE chunk. This reduces hundreds
    of filesystem open/close cycles per response down to a handful.
    """

    FLUSH_EVERY = 50  # flush buffered lines to disk after this many lines

    def __init__(self):
        self._file = None
        self._buffer = []
        self._log_path = None

    def set_target(self, chat_id, response_id):
        """Set the target log file once chat_id/response_id are known."""
        if self._log_path is not None:
            return
        self._log_path = _BASE / "logs" / f"{chat_id}/stream_log_{response_id}.log"
        self._log_path.parent.mkdir(parents=True, exist_ok=True)

    def write(self, line):
        """Buffer a line; flush to disk when the buffer reaches FLUSH_EVERY."""
        if self._log_path is None:
            return
        if self._file is None:
            self._file = self._log_path.open('a', encoding="utf-8")
        self._buffer.append(str(line) + "\n")
        if len(self._buffer) >= self.FLUSH_EVERY:
            self.flush()

    def flush(self):
        """Write buffered lines to disk."""
        if self._buffer and self._file is not None:
            self._file.write("".join(self._buffer))
            self._file.flush()
            self._buffer.clear()

    def close(self):
        """Flush remaining lines and close the file handle."""
        try:
            self.flush()
        finally:
            if self._file is not None:
                try:
                    self._file.close()
                except Exception:
                    pass
                self._file = None

    def __del__(self):
        # Safety net: ensure the handle is released if close() was skipped.
        try:
            self.close()
        except Exception:
            pass


def parse_stream(response) -> Generator[dict, None, None]:
    response_id_sent = False
    last_summary_title = None

    response_id=None
    errorScanned=False


    reasoningFound=False
    chat_id=None
    keep_alive_count=0

    log_buffer = _StreamLogBuffer()

    try:
        for line in response.iter_lines(decode_unicode=True):
            if not line:
                continue

            if response_id and chat_id:
                log_buffer.write(line)

            if errorScanned==False:
                try:
                    errorObj = json.loads(line)
                    if errorObj!=None and errorObj.get("success") == False:
                        data=errorObj.get("data")
                        if data.get("code")=="RateLimited":
                            template=str(data.get("template"))
                            num=str(data.get("num"))

                            value=template.replace('''{{num}}''',num)

                            yield {
                                "type":"error",
                                "code":data.get("code"),
                                "value":value
                            }

                        yield {
                            "type":"error",
                            "code":data.get("code"),
                            "value":data.get("details")
                        }
                    
                        break

                
                
                except json.JSONDecodeError:
                    errorScanned=True

            if not line.startswith("data: "):
                continue

            payload = line[6:].strip()

            if payload == "[DONE]":
                break

            try:
                event = json.loads(payload)
            except json.JSONDecodeError:
                continue

            if event.get("error"):
                data=event.get("error")
                yield {
                    "type":"error",
                    "code":data.get("code"),
                    "value":data.get("details")
                }
                break

            # Check for keep_alive response.info events and track count
            resp_info = event.get("response.info")
            if resp_info and isinstance(resp_info, dict) and resp_info.get("action") == "keep_alive":

                keep_alive_count += 1
                if keep_alive_count >= 5:
                    yield {
                        "type": "warnning",
                        "code": "Timeout",
                        "value": f"Stream timeout: received {keep_alive_count} keep_alive signals without progress"
                    }

                if keep_alive_count >= 10:
                    yield {
                        "type": "error",
                        "code": "Timeout",
                        "value": f"Stream timeout: received {keep_alive_count} keep_alive signals without progress"
                    }
                    break
                continue

            if not response_id_sent:
                resp_created = event.get("response.created")
                if resp_created and isinstance(resp_created, dict):
                    response_id = resp_created.get("response_id")
                    chat_id = resp_created.get("chat_id")
                if response_id and chat_id:
                    response_id_sent = True
                    log_buffer.set_target(chat_id, response_id)
                    log_buffer.write(line)
                    yield {
                        "type": "response_id",
                        "value": response_id,
                    }
                
            if response_id!=event.get('response_id'):
                continue

            usage=event.get('usage')

            if usage!=None:
                if usage.get("total_tokens")!=None:
                    yield{
                        'type':'tokens',
                        'value':int(usage.get("total_tokens"))
                    }

            cos=event.get("choices", [])

            if reasoningFound==False and len(cos)>0:
                choc=cos[0]
                cont=choc['delta']['content']

                if 'reason' in cont:
                    reasoningFound=True
                    yield {
                        "type": "reasoning",
                        "value": None,
                    }
        
            fExit=False
            for choice in event.get("choices", []):
                delta = choice.get("delta", {})
                phase = delta.get("phase")

                status=delta.get("status")
                role=delta.get('role')

                if phase=="answer" and status=="finished" and role=="assistant":
                    # The daily-limit notice arrives as a normal finished
                    # answer (extra.update_member). Surface it as its own event
                    # so the wrapper can show a proper error instead of
                    # treating it as a no-action turn and retrying forever.
                    extra = delta.get("extra") or {}
                    content = delta.get("content") or ""
                    if extra.get("update_member") or _looks_like_limit_notice(content):
                        yield {
                            "type": "limit_reached",
                            "value": content,
                            "recovery_time": extra.get("recovery_time"),
                        }
                    else:
                        yield {
                            "type": "finished",
                        }
                    fExit=True
                    break

                if delta.get('role')=='function':
                    yield {
                        "type": "function",
                        "name": delta.get("name"),
                    }
                    fExit=True
                    break
                

                if phase == "thinking_summary":
                    titles = (
                        delta.get("extra", {})
                        .get("summary_title", {})
                        .get("content", [])
                    )

                    if titles:
                        title = titles[-1]

                        if title != last_summary_title:
                            last_summary_title = title
                            yield {
                                "type": "summary_title",
                                "value": title,
                            }

                elif phase == "answer":

                    if delta.get("role") == "function":
                        yield {
                            "type": "function",
                            "name": delta.get("name", ""),
                        }
                        fExit=True
                        break
                    

                    yield {
                        "type": "answer_chunk",
                        "value": delta.get("content", ""),
                    }
            if fExit:
                break
    finally:
        log_buffer.close()
        response.close()
    yield {
        "type":"closed",

    }


def parse_answer(events):
    """
    Convert streamed answer chunks into structured events.
    
    Yields events incrementally:
    - status: as soon as the status string value is fully received.
    - action: as soon as EACH individual action object is fully received.
    - final: when the entire outer JSON object is complete.
    """

    collecting = False
    outer_brace_depth = 0
    in_string = False
    escape = False

    json_buffer = ""

    # State machine for tracking keys and arrays. Array NESTING depth is
    # tracked (not a boolean) so nested arrays inside action arguments
    # (questions[], options[], todos[]) are never mistaken for the close
    # of the "actions" array itself.
    current_string = ""
    last_string = None
    current_key = None
    array_depth = 0
    actions_array_depth = None

    # State machine for tracking individual action objects
    in_action_object = False
    action_brace_depth = 0
    action_buffer = ""

    status_sent = False
    reasoning_sent=False
    actions_sent = set()

    # Tool text streaming state: stream user_response description.
    # (ask_questions renders its own widget from the full action payload,
    # so its text is never streamed into the conversation.)
    current_tool = None
    streaming_tool_text = False

    # Live reasoning streaming: the top-level "reasoning" string is rendered
    # as it arrives (chunk events) instead of waiting for it to close.
    streaming_reasoning = False

    # Last significant (non-whitespace) character seen. Used to detect a new
    # action object starting while the previous one is still open, i.e. the
    # model omitted the previous action's closing brace.
    last_significant = ""

    def _parse_action_buffer(buffer_text):
        """Parse a completed action object buffer, repairing it if malformed.

        Returns the parsed action dict, or None when it is unrecoverable.
        """
        try:
            obj = json.loads(buffer_text)
        except json.JSONDecodeError as e:
            # Attempt to repair malformed action JSON before giving up
            try:
                obj = json.loads(jsonrepair(buffer_text))
            except (JSONRepairError, json.JSONDecodeError) as repair_err:
                Logger.error(f"[!] Failed to parse action JSON: {e} (repair failed: {repair_err})")
                return None
        if not isinstance(obj, dict):
            Logger.warn(f"[!] Parsed action is not a dict (got {type(obj).__name__}), skipping.")
            return None
        return obj

    def _new_action_event(obj):
        """Build an action event for obj if its id has not been emitted yet."""
        action_id = obj.get("id")
        if action_id and action_id not in actions_sent:
            actions_sent.add(action_id)
            return {"type": "action", "value": obj}
        # TEMP-DIAG(ask-debug): distinguish missing vs duplicate ids.
        if not action_id:
            Logger.warn(f"[diag] parser dropping action without id (tool={obj.get('tool')})")
        else:
            Logger.warn(f"[diag] parser dropping duplicate action id={action_id!r} (tool={obj.get('tool')})")
        return None

    def _salvage_unclosed_action():
        """Recover an action whose closing brace the model never sent.

        Called when a new action object begins while the previous one is still
        open at its top level. Returns the action event to emit, or None.

        The buffer already contains the opening '{' of the *new* action (the
        per-character append runs before brace tracking), so it is dropped
        along with the separating comma before repairing.
        """
        nonlocal in_action_object, action_brace_depth, action_buffer
        nonlocal current_tool, streaming_tool_text

        salvage = action_buffer
        if salvage.endswith("{"):
            salvage = salvage[:-1]
        salvage = salvage.rstrip().rstrip(",")

        obj = _parse_action_buffer(salvage)
        # Only accept a complete, identifiable action: a half-streamed object
        # would otherwise execute a tool with truncated arguments.
        if not (isinstance(obj, dict) and obj.get("id") and obj.get("tool")):
            Logger.warn(
                f"[diag] parser could not salvage unclosed action (tool={current_tool})"
            )
            obj = None

        in_action_object = False
        action_brace_depth = 0
        action_buffer = ""
        current_tool = None
        streaming_tool_text = False

        if obj is None:
            return None
        return _new_action_event(obj)

    for event in events:
        # Pass through function calls immediately
        if event["type"] == "function" or event['type']=="error" or event['type']=="closed":
            yield event
            # Release the underlying stream generator so parse_stream's
            # cleanup (response.close()) runs even on early bailout.
            if hasattr(events, "close"):
                events.close()
            return


        # Pass through everything except answer chunks
        if event["type"] != "answer_chunk":
            yield event
            continue

        chunk = event["value"]

        for ch in chunk:
            # 1. Ignore everything until the first JSON object starts
            if not collecting:
                if ch == "{":
                    collecting = True
                    outer_brace_depth = 1
                    json_buffer = "{"
                continue

            # Add to the main buffer (for the final fallback parse)
            json_buffer += ch

            # Add to the action buffer if we are inside an action object
            if in_action_object:
                action_buffer += ch

            # 2. Handle escaping inside strings
            if escape:
                escape = False
                _esc = {'n': '\n', 't': '\t', 'r': '\r', '"': '"', '\\': '\\', '/': '/', 'b': '\b', 'f': '\f'}
                decoded = _esc.get(ch, ch)
                # Keep the collected value accurate for the complete event.
                current_string += decoded
                if streaming_tool_text:
                    yield {"type": "stream_text", "value": decoded}
                elif streaming_reasoning:
                    yield {"type": "reasoning_chunk", "value": decoded}
                continue

            if ch == "\\":
                escape = True
                continue

            # 3. Handle string state
            if ch == '"':
                if in_string:
                    in_string = False
                    last_string = current_string
                    current_string = ""

                    # Yield status immediately when its string value is complete
                    if current_key == "status" and not status_sent:
                        status_sent = True
                        yield {
                            "type": "status",
                            "value": last_string,
                        }
                        current_key = None

                    elif current_key == "reasoning" and not reasoning_sent and not in_action_object:
                        reasoning_sent = True
                        yield {
                            "type": "reasoning",
                            "value": last_string,
                        }
                        current_key = None

                    # Capture tool name for stream_text detection
                    elif current_key == "tool":
                        current_tool = last_string
                        current_key = None
                        # Emit intent as soon as the tool name is known, so the
                        # UI can show "Reading file..." while the arguments are
                        # still streaming. The depth guard ensures only the
                        # action's own "tool" key fires: a nested
                        # {"arguments": {"tool": ...}} must not.
                        if in_action_object and action_brace_depth == 1 and last_string:
                            yield {"type": "tool_intent", "value": last_string}

                    # End streaming when the question/description string closes
                    if streaming_tool_text:
                        streaming_tool_text = False
                    if streaming_reasoning:
                        streaming_reasoning = False
                        yield {"type": "reasoning_end"}

                else:
                    in_string = True
                    current_string = ""
                    # Start streaming tool text if this is the value for
                    # user_response's "description"
                    if current_key == "description" and current_tool == "user_response":
                        streaming_tool_text = True
                    elif current_key == "reasoning" and not reasoning_sent and not in_action_object:
                        # The top-level reasoning string streams live so the UI
                        # can render it while the model is still writing it.
                        streaming_reasoning = True
                        yield {"type": "reasoning_start"}
                continue

            if in_string:
                current_string += ch
                if streaming_tool_text:
                    yield {"type": "stream_text", "value": ch}
                elif streaming_reasoning:
                    yield {"type": "reasoning_chunk", "value": ch}
                continue

            # 4. Outside string logic: track keys and arrays
            # Record the previous significant char before updating, so the
            # action-salvage check below knows what preceded a new '{'.
            _prev_significant = last_significant
            if not ch.isspace():
                last_significant = ch

            if ch == ':':
                current_key = last_string
                last_string = None
            elif ch in ',}]':
                last_string = None

            if ch == '[':
                if current_key == "actions" and actions_array_depth is None:
                    actions_array_depth = array_depth
                    current_key = None
                array_depth += 1
            elif ch == ']':
                if actions_array_depth is not None and array_depth == actions_array_depth + 1:
                    # This closes the actions array itself (nested arrays
                    # only decremented the depth above).
                    if in_action_object:
                        # The actions array closed while an action object was
                        # still open (missing closing brace in the stream).
                        # Salvage the buffered action before resetting.
                        obj = _parse_action_buffer(action_buffer[:-1])
                        if obj is not None:
                            action_event = _new_action_event(obj)
                            if action_event is not None:
                                yield action_event
                        in_action_object = False
                        action_buffer = ""
                        action_brace_depth = 0
                    actions_array_depth = None
                if array_depth > 0:
                    array_depth -= 1

            # 5. Track braces for outer JSON and inner action objects
            if ch == '{':
                # A new action is starting while the previous one is still open
                # at its top level: the model omitted that action's closing
                # brace (seen in production logs). Salvage it now instead of
                # swallowing it until the end-of-stream fallback, which would
                # delay its tool call behind the next action's whole argument
                # payload. The ',' check keeps nested objects (e.g. an argument
                # named "arguments": {...}) from being mistaken for a sibling.
                if (actions_array_depth is not None
                        and array_depth == actions_array_depth + 1
                        and in_action_object
                        and action_brace_depth == 1
                        and _prev_significant == ','):
                    _salvaged = _salvage_unclosed_action()
                    if _salvaged is not None:
                        yield _salvaged
                if actions_array_depth is not None and array_depth == actions_array_depth + 1 and not in_action_object:
                    # Starting a new action object
                    in_action_object = True
                    action_brace_depth = 1
                    action_buffer = "{"  # <--- FIX: Initialize buffer with the opening brace
                else:
                    # Nested brace
                    if in_action_object:
                        action_brace_depth += 1
                    else:
                        outer_brace_depth += 1

            elif ch == '}':
                if in_action_object:
                    action_brace_depth -= 1

                    # Action object is fully complete!
                    if action_brace_depth == 0:
                        obj = _parse_action_buffer(action_buffer)
                        if obj is not None:
                            action_event = _new_action_event(obj)
                            if action_event is not None:
                                yield action_event

                        # Reset action state for the next action in the array
                        in_action_object = False
                        action_buffer = ""
                        current_tool = None
                        streaming_tool_text = False
                else:
                    outer_brace_depth -= 1

            # 6. Entire outer JSON object received
            if collecting and outer_brace_depth == 0 and not in_action_object:
                try:
                    obj = json.loads(json_buffer)
                except json.JSONDecodeError as e:
                    # Attempt to repair malformed final JSON before giving up
                    try:
                        obj = json.loads(jsonrepair(json_buffer))
                        Logger.warn(f"[!] Repaired malformed final JSON ({e}) => {json_buffer}")
                    except (JSONRepairError, json.JSONDecodeError) as repair_err:
                        Logger.error(f"[!] Failed to parse final JSON: {e} (repair failed: {repair_err}) => {json_buffer}")
                        collecting = False
                        json_buffer = ""
                        continue

                # Fallback for status if it wasn't caught as a string
                if not status_sent and "status" in obj:
                    status_sent = True
                    yield {
                        "type": "status",
                        "value": obj["status"],
                    }

                if not reasoning_sent and "reasoning" in obj:
                    reasoning_sent = True
                    yield {
                        "type": "reasoning",
                        "value": obj["reasoning"],
                    }

                # Fallback for any actions that might have been missed
                for action in obj.get("actions", []):
                    if not isinstance(action, dict):
                        Logger.warn(f"[!] Action in fallback is not a dict (got {type(action).__name__}), skipping. => {json_buffer}")
                        continue
                    action_id = action.get("id")
                    if action_id and action_id not in actions_sent:
                        actions_sent.add(action_id)
                        yield {
                            "type": "action",
                            "value": action,
                        }
                    # TEMP-DIAG(ask-debug): missing ids were silently skipped.
                    # (Already-emitted ids re-seen here are normal; skip quietly.)
                    elif not action_id:
                        Logger.warn(f"[diag] fallback dropping action without id (tool={action.get('tool')})")

                # Yield the final complete object
                yield {
                    "type": "final",
                    "value": obj,
                }

                # Reset ALL state for potential subsequent JSON objects in the stream
                collecting = False
                json_buffer = ""
                outer_brace_depth = 0
                in_string = False
                escape = False
                current_string = ""
                last_string = None
                current_key = None
                array_depth = 0
                actions_array_depth = None
                in_action_object = False
                action_brace_depth = 0
                action_buffer = ""
                status_sent = False
                reasoning_sent = False
                actions_sent = set()
                current_tool = None
                streaming_tool_text = False
                streaming_reasoning = False
                last_significant = ""

def stream_events(response):
    """
    High-level generator used by the application.
    """
    yield from parse_answer(parse_stream(response))