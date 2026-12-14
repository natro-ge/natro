"""Keeping the server up and watched, beside her requests (the server runs each as a task):

- watchdog(): tells systemd she's alive every WATCHDOG_SECONDS (natro.service's WatchdogSec), so a hung event loop
  is killed and started again, not left answering nothing. Only under systemd (NOTIFY_SOCKET set).
- disk(): once an hour, a word to him when the disk her data is on is DISK_WARN_PERCENT full or more, at most once a
  day.
- heartbeat(): every HEARTBEAT_SECONDS, a GET to NATRO_HEARTBEAT_URL (a dead man's switch, e.g. healthchecks.io), so
  something outside the VPS tells him when the pings stop: the VPS down, or Natro not running. Sends nothing but the
  request itself. Off when the variable isn't set.
"""
import asyncio
import os
import shutil
import socket
import time
import urllib.request

from natro_agent import log

WATCHDOG_SECONDS = 20
DISK_SECONDS = 3600
DISK_WARN_PERCENT = 80
DISK_WARN_EVERY = 24 * 3600
HEARTBEAT_SECONDS = 300


def notify(message, address=None):
    """Send a message to systemd's notify socket (sd_notify); False when there's none (not under systemd)."""
    address = address if address is not None else os.environ.get("NOTIFY_SOCKET", "")
    if not address or not hasattr(socket, "AF_UNIX"):
        return False
    if address.startswith("@"):  # an abstract socket
        address = "\0" + address[1:]
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
            sock.sendto(message.encode(), address)
        return True
    except OSError:
        return False


async def watchdog():
    if not notify("READY=1"):
        return
    while True:
        notify("WATCHDOG=1")
        await asyncio.sleep(WATCHDOG_SECONDS)


def disk_percent(path):
    usage = shutil.disk_usage(path)
    return 100 * usage.used / usage.total


class Disk:
    """tell(text): how he's told (delivery.Delivery.tell; False when no device showed it). path: a folder on the
    disk to watch."""

    def __init__(self, tell, path, percent=disk_percent, clock=time.monotonic):
        self.tell = tell
        self.path = path
        self.percent = percent
        self.clock = clock
        self.warned = None  # when he was last told

    def check(self):
        used = self.percent(self.path)
        if used < DISK_WARN_PERCENT:
            return False
        if self.warned is not None and self.clock() - self.warned < DISK_WARN_EVERY:
            return False
        log.write("upkeep", event="disk", percent=round(used, 1))
        if self.tell(f"The VPS's disk is {used:.0f}% full. Something should be cleared before it fills up.") is False:
            return False  # no device showed it: again at the next check
        self.warned = self.clock()
        return True

    async def run(self):
        while True:
            try:
                self.check()
            except Exception as e:
                log.write("error", step="disk", error=repr(e))
            await asyncio.sleep(DISK_SECONDS)


def _ping(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "natro"}), timeout=15) as answer:
        return answer.status


async def heartbeat(url=None, ping=_ping):
    url = url if url is not None else os.environ.get("NATRO_HEARTBEAT_URL", "")
    if not url:
        return
    failed = False
    while True:
        try:
            await asyncio.to_thread(ping, url)
            failed = False
        except Exception as e:
            if not failed:  # once until it works again, not every 5 minutes
                log.write("error", step="heartbeat", error=repr(e))
            failed = True
        await asyncio.sleep(HEARTBEAT_SECONDS)
