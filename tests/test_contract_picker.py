"""The contract picker modal shown before an option Open (ContractPickerScreen)."""

from dataclasses import replace

from textual.app import App
from textual.widgets import DataTable, Static

import pytest

from app import ContractPickerScreen, abbreviate_volume
from conftest import make_opt

BEST = make_opt(local_symbol="BEST", strike=505.0, delta=0.40, gamma=0.05)
NEXT = make_opt(local_symbol="NEXT", strike=510.0, delta=0.32, gamma=0.04)
RANKED = [(BEST, 0.91), (NEXT, 0.74)]


class Host(App):
    """Pushes the picker and keeps what it was dismissed with."""

    def __init__(self, ranked=RANKED, live=None, connected=lambda: True, eligible=None):
        super().__init__()
        self.eligible = eligible or (lambda opt: True)
        self.live = live if live is not None else {}
        self.connected = connected
        self.ranked = ranked
        self.result = "still open"

    def on_mount(self):
        screen = ContractPickerScreen(
            "CALL",
            "SPY",
            self.ranked,
            read=lambda opt: self.live.get(opt.local_symbol, opt),
            quantity_for=lambda mid: 9,
            is_connected=lambda: self.connected(),
            still_eligible=lambda opt: self.eligible(opt),
        )
        self.push_screen(screen, callback=self._done)

    def _done(self, result):
        self.result = result


def table_of(app) -> DataTable:
    return app.screen.query_one(DataTable)


def column(app, name: str) -> list[str]:
    table = table_of(app)
    index = [str(c.label) for c in table.columns.values()].index(name)
    return [str(table.get_row_at(i)[index]) for i in range(table.row_count)]


async def test_picker_lists_the_ranking_with_the_best_contract_selected():
    app = Host()
    async with app.run_test() as pilot:
        await pilot.pause()
        assert column(app, "STRIKE") == ["505", "510"]
        assert column(app, "DELTA") == ["0.40", "0.32"]
        assert column(app, "GAMMA") == ["0.0500", "0.0400"]
        assert table_of(app).cursor_row == 0
        assert str(app.screen.query_one("#picker_title", Static).content) == (
            "-- CALL SPY: PICK A CONTRACT --"
        )


async def test_table_has_only_the_wanted_columns_and_the_expiry_heads_it():
    app = Host(live={"BEST": replace(BEST, volume=41367)})
    async with app.run_test() as pilot:
        await pilot.pause()
        labels = [str(c.label) for c in table_of(app).columns.values()]
        assert labels == [
            "STRIKE", "BID", "ASK", "SPREAD", "DELTA", "GAMMA", "IV", "VOL", "SCORE"
        ]  # fmt: skip
        assert str(app.screen.query_one("#picker_expiry", Static).content) == (
            "2026-10-09"
        )
        assert column(app, "SPREAD")[0] == "0.04"
        assert column(app, "VOL")[0] == "41.4K"


@pytest.mark.parametrize(
    "volume, text",
    [
        (0, "0"), (850, "850"), (999, "999"), (1000, "1K"), (1500, "1.5K"),
        (41367, "41.4K"), (1_250_000, "1.2M"), (float("nan"), "0"),
    ],
)  # fmt: skip
def test_abbreviate_volume(volume, text):
    assert abbreviate_volume(volume) == text


async def test_enter_buys_the_contract_the_cursor_moved_to_at_its_live_quote():
    live_next = replace(NEXT, bid=2.00, ask=2.10)
    app = Host(live={"NEXT": live_next})
    async with app.run_test() as pilot:
        await pilot.press("down", "enter")
        await pilot.pause()
    assert app.result == live_next
    assert app.result.mid == 2.05


async def test_enter_without_moving_buys_the_best_contract():
    app = Host()
    async with app.run_test() as pilot:
        await pilot.press("enter")
        await pilot.pause()
    assert app.result == BEST


async def test_escape_cancels_without_a_contract():
    app = Host()
    async with app.run_test() as pilot:
        await pilot.press("down", "escape")
        await pilot.pause()
    assert app.result is None


def footer(app) -> str:
    return str(app.screen.query_one("#picker_footer", Static).content)


async def test_footer_sizes_the_selected_contract_at_its_live_mid():
    app = Host()
    async with app.run_test() as pilot:
        await pilot.pause()
        assert "9 contracts" in footer(app)
        assert "~$918.00" in footer(app)  # 9 x $1.02 mid x 100

        app.live["NEXT"] = replace(NEXT, bid=2.00, ask=2.10)
        await pilot.press("down")
        await pilot.pause()
        assert "~$1,845.00" in footer(app)  # 9 x $2.05 x 100


async def test_enter_is_refused_while_the_selected_contract_has_no_live_quote():
    app = Host(live={"BEST": replace(BEST, bid=float("nan"), ask=float("nan"))})
    async with app.run_test() as pilot:
        await pilot.press("enter")
        await pilot.pause()
        assert app.result == "still open"
        assert "no live bid/ask" in footer(app)

        await pilot.press("down", "enter")  # NEXT quotes fine
        await pilot.pause()
    assert app.result == NEXT


async def test_numbers_refresh_live_without_moving_rows_or_the_cursor():
    app = Host()
    async with app.run_test() as pilot:
        await pilot.press("down")
        app.live["BEST"] = replace(BEST, bid=3.00, ask=3.10)
        await pilot.pause(0.7)
        assert column(app, "BID") == ["3.00", "1.00"]
        assert column(app, "STRIKE") == ["505", "510"]
        assert table_of(app).cursor_row == 1


async def test_a_contract_that_stops_passing_the_filters_is_flagged_but_selectable():
    app = Host(eligible=lambda opt: opt.local_symbol != "BEST")
    async with app.run_test() as pilot:
        await pilot.pause(0.7)
        flagged, normal = (table_of(app).get_row_at(i)[0] for i in range(2))
        assert flagged.style == "yellow"
        assert getattr(normal, "style", "") != "yellow"

        await pilot.press("enter")
        await pilot.pause()
    assert app.result == BEST


async def test_losing_the_ib_connection_closes_the_picker_without_a_contract():
    state = {"up": True}
    app = Host(connected=lambda: state["up"])
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app.result == "still open"
        state["up"] = False
        await pilot.pause(0.7)
    assert app.result is None
