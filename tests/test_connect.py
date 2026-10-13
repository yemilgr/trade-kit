"""Connecting IBClient to whichever TWS/Gateway API port is listening."""

import asyncio

import pytest
from ib_async import PnL

from conftest import messages
from src.models import LogLevel, TradingMode


class Ports:
    """Local listening sockets standing in for TWS/Gateway API ports."""

    def __init__(self):
        self.servers: dict[int, asyncio.Server] = {}

    async def listen(self, port: int = 0) -> int:
        server = await asyncio.start_server(
            lambda reader, writer: writer.close(), "127.0.0.1", port
        )
        port = server.sockets[0].getsockname()[1]
        self.servers[port] = server
        return port

    async def stop(self, port: int):
        server = self.servers.pop(port)
        server.close()
        await server.wait_closed()

    async def free(self) -> int:
        """A port nothing listens on."""
        port = await self.listen()
        await self.stop(port)
        return port


@pytest.fixture
async def ports():
    ports = Ports()
    yield ports
    for port in list(ports.servers):
        await ports.stop(port)


@pytest.fixture
def offline(client):
    client.connected = False
    return client


async def test_connects_to_the_paper_port_that_is_listening(offline, ib, ports):
    paper, live = await ports.listen(), await ports.free()
    offline.ports = {paper: TradingMode.PAPER, live: TradingMode.LIVE}

    assert await offline.connect()

    assert ib.connected_port == paper
    assert offline.mode is TradingMode.PAPER


async def test_refuses_to_pick_when_paper_and_live_ports_both_listen(
    offline, ib, ports, logs
):
    paper, live = await ports.listen(), await ports.listen()
    offline.ports = {paper: TradingMode.PAPER, live: TradingMode.LIVE}

    assert not await offline.connect()

    assert ib.connected_port is None
    assert offline.mode is None
    [error] = messages(logs, LogLevel.ERROR)
    assert str(paper) in error and str(live) in error


async def test_fails_naming_the_ports_tried_when_none_listens(offline, ib, ports, logs):
    paper, live = await ports.free(), await ports.free()
    offline.ports = {paper: TradingMode.PAPER, live: TradingMode.LIVE}

    assert not await offline.connect()

    assert ib.connected_port is None
    [error] = messages(logs, LogLevel.ERROR)
    assert "127.0.0.1" in error and str(paper) in error and str(live) in error


@pytest.mark.parametrize(
    "port_mode, account",
    [(TradingMode.PAPER, "U1234567"), (TradingMode.LIVE, "DU1234567")],
)
async def test_disconnects_when_the_account_contradicts_the_ports_mode(
    offline, ib, ports, logs, port_mode, account
):
    ib.accounts = [account]
    offline.ports = {await ports.listen(): port_mode}

    assert not await offline.connect()

    assert not ib.isConnected()
    assert offline.mode is None
    [error] = messages(logs, LogLevel.ERROR)
    assert account in error


async def test_reconnecting_follows_a_switch_from_paper_to_live_and_warns(
    offline, ib, ports, logs
):
    paper, live = await ports.listen(), await ports.free()
    offline.ports = {paper: TradingMode.PAPER, live: TradingMode.LIVE}
    assert await offline.connect()

    await offline.disconnect()
    assert offline.mode is None
    await ports.stop(paper)
    await ports.listen(live)
    ib.accounts = ["U1234567"]

    assert await offline.connect()

    assert ib.connected_port == live
    assert offline.mode is TradingMode.LIVE
    [warning] = messages(logs, LogLevel.WARNING)
    assert "PAPER" in warning and "LIVE" in warning


async def test_a_failed_reconnect_after_ib_drops_leaves_the_client_offline(
    offline, ib, ports
):
    paper = await ports.listen()
    offline.ports = {paper: TradingMode.PAPER}
    assert await offline.connect()
    await ports.stop(paper)
    ib.disconnect()  # TWS/Gateway went away on its own

    assert not await offline.connect()

    assert not offline.connected
    assert offline.mode is None


async def test_switching_modes_drops_the_previous_accounts_day_loss(
    offline, ib, ports, monkeypatch
):
    monkeypatch.setenv("DAILY_LOSS_PERCENT", "5")
    paper, live = await ports.listen(), await ports.free()
    offline.ports = {paper: TradingMode.PAPER, live: TradingMode.LIVE}
    assert await offline.connect()
    ib.pnlEvent.emit(PnL(account="DU1", dailyPnL=-6000))
    assert offline.daily_loss_limit_reached()

    await offline.disconnect()
    await ports.stop(paper)
    await ports.listen(live)
    ib.accounts = ["U1234567"]
    assert await offline.connect()

    assert not offline.daily_loss_limit_reached()
