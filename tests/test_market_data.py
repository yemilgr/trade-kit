"""Streaming stock quotes through IBClient."""

from conftest import messages
from src.models import LogLevel


async def test_unsubscribe_releases_the_market_data_line_it_opened(client, ib, logs):
    await client.subscribe_market_data("AAPL")
    await client.unsubscribe_market_data("AAPL")

    assert len(ib.subscribed) == 1
    assert ib.unsubscribed == ib.subscribed
    assert messages(logs, LogLevel.ERROR) == []


async def test_subscribing_twice_opens_one_line(client, ib, logs):
    await client.subscribe_market_data("AAPL")
    await client.subscribe_market_data("AAPL")

    assert len(ib.subscribed) == 1
    assert any("AAPL" in m for m in messages(logs, LogLevel.WARNING))


async def test_subscribing_to_an_unknown_symbol_opens_no_line(client, ib, logs):
    ib.unknown_symbols.add("ZZZZ")

    await client.subscribe_market_data("ZZZZ")

    assert ib.subscribed == []
    assert any("ZZZZ" in m for m in messages(logs, LogLevel.ERROR))
