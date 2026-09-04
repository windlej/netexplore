"""Shared Textual widgets for the netexplore screens."""

from __future__ import annotations

from collections.abc import Sequence

from rich.text import Text
from textual.app import ComposeResult
from textual.message import Message
from textual.widget import Widget
from textual.widgets import OptionList, Static
from textual.widgets.option_list import Option

EMPTY_HINT = "run 'netexplore snapshot --all' first"


def empty_hint_text() -> Text:
    """The italic hint shown on any empty TUI screen."""
    return Text(EMPTY_HINT, style="italic dim")


class EmptyHint(Static):
    """A centered hint telling the user to run a snapshot first."""

    DEFAULT_CSS = """
    EmptyHint {
        height: 1fr;
        width: 1fr;
        content-align: center middle;
    }
    """

    def __init__(self, message: str | None = None) -> None:
        super().__init__(Text(message or EMPTY_HINT, style="italic dim"), id="empty-hint")


class StatCards(Widget):
    """A row of labeled numeric summary cards for the Dashboard."""

    DEFAULT_CSS = """
    StatCards {
        height: 4;
        margin: 0 2 1 2;
    }
    StatCards > Static {
        width: 1fr;
        height: 4;
        margin: 0 1;
        background: $panel;
        border: round $primary;
        content-align: center middle;
    }
    """

    def __init__(self, cards: Sequence[tuple[str, int]]) -> None:
        super().__init__()
        self._cards = list(cards)

    def compose(self) -> ComposeResult:
        for label, value in self._cards:
            yield Static(_card_text(label, value))


def _card_text(label: str, value: int) -> Text:
    return Text.assemble((str(value), "bold"), "\n", (label, "dim"))


class Sidebar(Widget):
    """Left-hand navigation column listing the six netexplore screens."""

    DEFAULT_CSS = """
    Sidebar {
        width: 22;
        height: 1fr;
        background: $surface;
        border-right: solid $primary;
    }
    Sidebar .brand {
        height: 3;
        content-align: center middle;
        text-style: bold underline;
        color: $accent;
    }
    Sidebar OptionList {
        width: 100%;
        height: 1fr;
    }
    Sidebar OptionList > .option-list--option {
        padding: 0 1;
    }
    """

    class NavSelected(Message):
        """Posted when the user activates a screen from the sidebar."""

        def __init__(self, screen: str) -> None:
            super().__init__()
            self.screen = screen

    def __init__(self, items: Sequence[tuple[str, str]], active: str) -> None:
        super().__init__()
        self._items = list(items)
        self._active = active

    def compose(self) -> ComposeResult:
        yield Static("netexplore", classes="brand")
        yield OptionList(id="nav")

    def on_mount(self) -> None:
        self._rebuild()

    def set_active(self, screen: str) -> None:
        """Highlight ``screen`` in the navigation list."""
        self._active = screen
        self._rebuild()

    def _rebuild(self) -> None:
        option_list = self.query_one("#nav", OptionList)
        option_list.clear_options()
        for screen, title in self._items:
            marker = "▸" if screen == self._active else " "
            option_list.add_option(Option(f"{marker} {title}", id=screen))

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        if event.option_id is not None:
            self.post_message(Sidebar.NavSelected(event.option_id))
