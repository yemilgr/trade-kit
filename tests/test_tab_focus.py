"""Tab alternates between the positions and orders tables only."""


async def test_tab_alternates_between_positions_and_orders_tables(app):
    async with app.run_test() as pilot:
        await pilot.pause()
        seen = [app.focused.id]
        for key in ("tab", "tab", "tab", "shift+tab", "shift+tab"):
            await pilot.press(key)
            seen.append(app.focused.id)
        assert seen == [
            "positions_table",
            "orders_table",
            "positions_table",
            "orders_table",
            "positions_table",
            "orders_table",
        ]
