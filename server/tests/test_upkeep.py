import asyncio
import socket
import sys

import pytest

from natro_agent import upkeep


def test_disk_warns_at_80_percent_once_a_day():
    told, now = [], [0.0]
    used = [79.0]
    disk = upkeep.Disk(told.append, "/", percent=lambda path: used[0], clock=lambda: now[0])
    assert not disk.check() and told == []
    used[0] = 85.0
    assert disk.check() and "85% full" in told[0]
    now[0] += 3600
    assert not disk.check() and len(told) == 1  # not again the same day
    now[0] += upkeep.DISK_WARN_EVERY
    assert disk.check() and len(told) == 2


def test_notify_without_systemd_says_so(monkeypatch):
    monkeypatch.delenv("NOTIFY_SOCKET", raising=False)
    assert upkeep.notify("WATCHDOG=1") is False
    assert asyncio.run(upkeep.watchdog()) is None  # returns at once: nothing to tell


@pytest.mark.skipif(sys.platform == "win32" or not hasattr(socket, "AF_UNIX"), reason="Unix sockets")
def test_notify_reaches_the_socket(tmp_path):
    path = str(tmp_path / "notify")
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as server:
        server.bind(path)
        assert upkeep.notify("WATCHDOG=1", path)
        assert server.recv(100) == b"WATCHDOG=1"


def test_heartbeat_off_without_a_url(monkeypatch):
    monkeypatch.delenv("NATRO_HEARTBEAT_URL", raising=False)
    assert asyncio.run(upkeep.heartbeat()) is None


def test_heartbeat_pings_and_survives_failures(monkeypatch):
    pinged = []
    real_sleep = asyncio.sleep

    def ping(url):
        pinged.append(url)
        if len(pinged) == 1:
            raise OSError("down")

    async def short_sleep(seconds):
        if len(pinged) >= 3:
            raise asyncio.CancelledError
        await real_sleep(0)

    monkeypatch.setattr(upkeep.asyncio, "sleep", short_sleep)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(upkeep.heartbeat("https://hc.example/abc", ping))
    assert pinged == ["https://hc.example/abc"] * 3
