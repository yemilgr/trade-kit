from textual.app import App, ComposeResult
from textual.containers import HorizontalGroup, VerticalScroll
from textual.widgets import Footer, Header, Static, Button
from textual.binding import Binding


class Connection(HorizontalGroup):
    """Widget to display connection status."""

    def compose(self) -> ComposeResult:
        """Create child widgets for the connection status."""
        yield Static("Connection Status: Connected", id="conn_status")
        yield Button("Disconnect", id="disconnect_btn")

class OptionsTrader(App):
    """Options Trading TUI Application."""

    CSS_PATH = "app.css"
    BINDINGS = [("q", "quit", "Quit"), ("d", "toggle_dark", "Toggle dark mode")]

    def compose(self) -> ComposeResult:
        """Create child widgets for the app."""
        yield Header()
        yield VerticalScroll(Connection())
        yield Footer()

    def action_toggle_dark(self) -> None:
        """An action to toggle dark mode."""
        self.theme = (
            "textual-dark" if self.theme == "textual-light" else "textual-light"
        )

    def action_quit(self):
        """Quit the application."""
        # await self.client.disconnect()
        self.exit()


if __name__ == "__main__":
    app = OptionsTrader()
    app.run()
