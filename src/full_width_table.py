"""A DataTable whose columns take the whole width of the widget.

Textual sizes each column to its content and has no flexible or percentage
columns (and CSS can't reach them), so this hooks its private dimension
update. tests/test_full_width_tables.py covers it across Textual upgrades.
"""

from collections.abc import Iterable

from textual import events
from textual.widgets import DataTable
from textual.widgets.data_table import RowKey


class FullWidthDataTable(DataTable):
    """Shares the room left over by the content equally between the columns.

    A column is never narrower than its content: when they don't all fit, they
    keep their natural widths and the table scrolls sideways.
    """

    def on_resize(self, _: events.Resize) -> None:
        self._refit()

    def watch_show_vertical_scrollbar(self) -> None:
        # The scrollbar takes room from the columns without resizing the widget
        self._refit()

    def _refit(self) -> None:
        self._require_update_dimensions = True
        self.check_idle()

    def _update_dimensions(self, new_rows: Iterable[RowKey]) -> None:
        # Measures the new rows into each column's content_width
        super()._update_dimensions(new_rows)
        if self._fit_columns():
            super()._update_dimensions(())  # the scrollable size, again
            self._clear_caches()
            self._update_count += 1
            self.refresh()

    def _fit_columns(self) -> bool:
        """Set the column widths; True when any of them changed."""
        columns = self.ordered_columns
        if not columns:
            return False
        natural = sum(c.content_width + 2 * self.cell_padding for c in columns)
        spare = self.scrollable_content_region.width - natural
        changed = False
        for index, column in enumerate(columns):
            before = column.get_render_width(self)
            if spare > 0:
                share, remainder = divmod(spare, len(columns))
                column.width = column.content_width + share + (index < remainder)
                column.auto_width = False
            else:
                column.auto_width = True
            changed |= column.get_render_width(self) != before
        return changed
