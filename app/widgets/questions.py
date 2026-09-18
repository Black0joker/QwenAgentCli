from textual.widgets import Static
from textual.binding import Binding
from textual.message import Message
from textual.containers import Container
from textual.events import Key
from app.utils.markup import safe_escape as escape


CUSTOM_ANSWER_VALUE = "__custom__"


class QuestionOption(Static):
    """A single selectable answer option."""
    DEFAULT_CSS = """
    QuestionOption {
        color: #8b949e;
        padding: 0 1;
        height: 1;
    }
    QuestionOption.selected {
        color: #58a6ff;
        background: #1c2733;
    }
    """

    def __init__(self, label: str, value: str, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.label = label
        self.value = value
        self.selected = False

    def render(self) -> str:
        if self.selected:
            return f"[bold #58a6ff]\u25b8 {escape(self.label)}[/bold #58a6ff]"
        else:
            return f"  {escape(self.label)}"

    def set_selected(self, selected: bool):
        self.selected = selected
        if selected:
            self.add_class("selected")
        else:
            self.remove_class("selected")
        self.refresh()


class QuestionsWidget(Container):
    """Interactive multi-question widget with arrow-key navigation.

    Shows one question at a time: up/down moves between its options,
    enter selects and advances. The last row of every question is a
    custom-answer entry that hands text input back to the input box.
    Escape cancels the whole flow.
    """

    BINDINGS = [
        Binding("up", "cursor_up", "Up", show=False),
        Binding("down", "cursor_down", "Down", show=False),
        Binding("enter", "select", "Select"),
        Binding("escape", "cancel", "Cancel"),
    ]
    NUMBER_KEYS = ("1", "2", "3", "4", "5", "6", "7", "8", "9")

    can_focus = True
    can_focus_children = False

    DEFAULT_CSS = """
    QuestionsWidget {
        height: auto;
        max-height: 14;
        background: #161b22;
        border: solid #30363d;
        padding: 0;
        overflow-y: auto;
    }
    QuestionsWidget .questions-header {
        height: auto;
        padding: 0 1;
        background: #1c2128;
        color: #c9d1d9;
    }
    QuestionsWidget .questions-options {
        height: auto;
        padding: 0;
    }
    """

    class Answered(Message):
        """Posted when every question has an answer.

        answers: list of {"question": str, "answer": str, "source": "option"|"custom"}.
        """
        def __init__(self, answers: list):
            self.answers = answers
            super().__init__()

    class CustomRequested(Message):
        """Posted when the user picks the custom-answer row (needs the input box)."""
        def __init__(self, question_index: int):
            self.question_index = question_index
            super().__init__()

    class Cancelled(Message):
        """Posted when the user presses escape."""
        def __init__(self):
            super().__init__()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.questions = []
        self.question_index = 0
        self.option_index = 0
        self.answers = []
        self._header_static = None
        self._options_container = None
        self._rows = []

    def compose(self):
        """Create the header and the options container."""
        from textual.containers import Vertical
        self._header_static = Static("", classes="questions-header")
        yield self._header_static
        self._options_container = Vertical(classes="questions-options")
        yield self._options_container

    @staticmethod
    def validate_questions(payload) -> list:
        """Validate an ask_questions arguments payload.

        Returns a cleaned list of {"question": str, "options": [str]} or
        an empty list when the payload is invalid.
        """
        if not isinstance(payload, dict):
            return []
        questions = payload.get("questions")
        if not isinstance(questions, list) or not questions:
            return []
        cleaned = []
        for item in questions:
            if not isinstance(item, dict):
                return []
            question = item.get("question")
            options = item.get("options")
            if not isinstance(question, str) or not question.strip():
                return []
            if not isinstance(options, list) or not options:
                return []
            if not all(isinstance(o, str) and o.strip() for o in options):
                return []
            cleaned.append({"question": question.strip(), "options": [o.strip() for o in options]})
        return cleaned

    def set_questions(self, questions: list) -> None:
        """Load a validated question list and render the first question.

        If the payload is identical to the current one (e.g. a stream rewind
        re-delivered the same ask_questions action), in-progress answers are
        preserved and only the current index is re-rendered.
        """
        if (
            self.questions
            and self.answers
            and self.question_index < len(self.questions)
            and questions == self.questions
        ):
            self._render_current()
            return
        self.questions = questions
        self.question_index = 0
        self.answers = []
        self._render_current()

    def _render_current(self) -> None:
        """Render the rows for the current question."""
        if self._header_static is None or self._options_container is None:
            return
        if not self.questions or self.question_index >= len(self.questions):
            return
        current = self.questions[self.question_index]
        total = len(self.questions)
        self._header_static.update(
            f"[bold #58a6ff]Question {self.question_index + 1} of {total}[/bold #58a6ff] "
            f"{escape(current['question'])}"
        )
        # Rebuild option rows: one numbered row per preset option plus the
        # numbered custom entry.
        self._options_container.remove_children()
        self._rows = [
            QuestionOption(f"{n}) {opt}", opt, classes="questions-option")
            for n, opt in enumerate(current["options"], 1)
        ]
        self._rows.append(
            QuestionOption(f"{len(self._rows) + 1}) \u270e Custom answer...", CUSTOM_ANSWER_VALUE, classes="questions-option")
        )
        self._options_container.mount(*self._rows)
        self.option_index = 0
        self._rows[0].set_selected(True)

    def _move(self, delta: int) -> None:
        """Move the selection cursor within the current question."""
        if not self._rows:
            return
        new_index = self.option_index + delta
        if 0 <= new_index < len(self._rows):
            self._rows[self.option_index].set_selected(False)
            self.option_index = new_index
            self._rows[self.option_index].set_selected(True)

    def on_key(self, event: Key) -> None:
        """Handle key events directly to ensure they work."""
        if event.key == "up":
            event.prevent_default()
            event.stop()
            self.action_cursor_up()
        elif event.key == "down":
            event.prevent_default()
            event.stop()
            self.action_cursor_down()
        elif event.key == "enter":
            event.prevent_default()
            event.stop()
            self.action_select()
        elif event.key == "escape":
            event.prevent_default()
            event.stop()
            self.action_cancel()
        elif event.key in self.NUMBER_KEYS:
            event.prevent_default()
            event.stop()
            self.action_select_number(int(event.key))

    def action_cursor_up(self):
        """Move selection up."""
        self._move(-1)

    def action_cursor_down(self):
        """Move selection down."""
        self._move(1)

    def action_select(self):
        """Select the current row: record preset answers, defer custom ones."""
        if not self._rows:
            return
        value = self._rows[self.option_index].value
        if value == CUSTOM_ANSWER_VALUE:
            self.post_message(self.CustomRequested(self.question_index))
        else:
            self._record_answer(value, "option")

    def action_select_number(self, number: int):
        """Quick-select row by its displayed number (1-based)."""
        index = number - 1
        if not self._rows or not (0 <= index < len(self._rows)):
            return
        self._rows[self.option_index].set_selected(False)
        self.option_index = index
        self._rows[self.option_index].set_selected(True)
        self.action_select()

    def action_cancel(self):
        """Cancel the whole question flow."""
        self.post_message(self.Cancelled())

    def submit_custom(self, text: str) -> None:
        """Record a free-text answer for the current question and advance."""
        cleaned = (text or "").strip()
        if not cleaned:
            return
        self._record_answer(cleaned, "custom")

    def _record_answer(self, answer: str, source: str) -> None:
        """Store an answer and advance (or finish when all are answered)."""
        if not self.questions or self.question_index >= len(self.questions):
            return
        self.answers.append({
            "question": self.questions[self.question_index]["question"],
            "answer": answer,
            "source": source,
        })
        self.question_index += 1
        # Invariant: Answered fires only with a complete answer set, so a
        # partial submission can never start a run, whatever triggered this.
        if self.question_index >= len(self.questions) and len(self.answers) == len(self.questions):
            self.post_message(self.Answered(list(self.answers)))
        elif self.question_index < len(self.questions):
            self._render_current()
        else:
            # Answer/position mismatch: re-sync to collected answers and stay open.
            self.question_index = len(self.answers)
            if self.question_index < len(self.questions):
                self._render_current()

    def reset(self):
        """Clear state for reuse."""
        self.questions = []
        self.question_index = 0
        self.option_index = 0
        self.answers = []
        self._rows = []
        if self._header_static is not None:
            self._header_static.update("")
        if self._options_container is not None:
            self._options_container.remove_children()
