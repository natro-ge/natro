"""Text between his devices' clipboards: sent from one (the tray, the tile), asked of Natro (quick, with no model),
or text she puts on one. Never kept on disk; kept in memory for an offline device, for an hour."""
import asyncio
import time

import pytest

from conftest import FakeClient, message, run, text, tool_use
from natro_agent import clipboard as clipboards
from natro_agent import quick
from natro_agent.agent import Agent
from natro_agent.clipboard import Clipboard
from natro_agent.server import Server
from natro_agent.tools import ToolError
from test_shared_chat import devices, hello


def sharing(name, label):
    return {**hello(name, label), "clipboard": True}


def answer_clipboard(text=None, error=None):
    async def answer(device):
        asked = await device.next("clipboard_request")
        await device.send(type="clipboard_text", id=asked["id"], **({"error": error} if error else {"text": text}))
    return answer


def test_his_clipboard_goes_from_the_pc_to_the_phone():
    server = Server(Agent(client=FakeClient()))

    async def play(pc, phone):
        await pc.send(type="clipboard", to="phone", text="https://example.com/a")
        return await pc.next("clipboard_sent"), await phone.next("clipboard")

    sent, came = run(devices(server, sharing("pc", "PC"), sharing("phone", "phone"), play=play))
    assert sent == {"type": "clipboard_sent", "to": "phone", "waiting": False}
    assert came == {"type": "clipboard", "text": "https://example.com/a", "from": "pc"}


def test_an_offline_phone_gets_the_latest_when_its_back_within_the_hour(monkeypatch):
    server = Server(Agent(client=FakeClient()))

    async def first(pc):
        await pc.send(type="clipboard", to="phone", text="old")
        await pc.send(type="clipboard", to="phone", text="1234")
        await pc.next("clipboard_sent")
        return await pc.next("clipboard_sent")

    assert run(devices(server, sharing("pc", "PC"), play=first))["waiting"] is True

    async def back(phone):
        return await phone.next("clipboard")

    assert run(devices(server, sharing("phone", "phone"), play=back))["text"] == "1234"  # the latest only

    async def again(pc):
        await pc.send(type="clipboard", to="phone", text="stale")
        await pc.next("clipboard_sent")

    run(devices(server, sharing("pc", "PC"), play=again))
    later = time.time() + clipboards.KEEP_SECONDS + 1
    monkeypatch.setattr(clipboards.time, "time", lambda: later)

    async def too_late(phone):  # anything it was sent on connecting comes before this answer
        await phone.send(type="clipboard", to="pc", text="x")
        await phone.next("clipboard_sent")
        return phone.seen

    assert not any(m.get("type") == "clipboard" for m in run(devices(server, sharing("phone", "phone"), play=too_late)))


def test_an_old_app_or_nothing_to_send_is_said():
    server = Server(Agent(client=FakeClient()))

    async def play(pc, phone):
        await pc.send(type="clipboard", to="phone", text="hello")
        old = await pc.next("clipboard_failed")
        await pc.send(type="clipboard", to="phone", text="  ")
        empty = await pc.next("clipboard_failed")
        await pc.send(type="clipboard", to="pc", text="hello")
        return old, empty, await pc.next("clipboard_failed")

    old, empty, itself = run(devices(server, sharing("pc", "PC"), hello("phone", "phone"), play=play))
    assert "needs updating" in old["message"] and "no text" in empty["message"] and "other device" in itself["message"]


def test_asked_with_no_model_natro_copies_the_pcs_clipboard_to_the_phone():
    client = FakeClient()
    server = Server(Agent(client=client))

    async def play(pc, phone):
        await phone.send(type="text", id="r1", text="Send my clipboard to the phone")
        await answer_clipboard("482913")(pc)
        came = await phone.next("clipboard")
        return came, await phone.next("reply")

    came, reply = run(devices(server, sharing("pc", "PC"), sharing("phone", "phone"), play=play))
    assert came == {"type": "clipboard", "text": "482913", "from": "pc"}
    assert reply["text"] == "Copied to the phone's clipboard: 482913"
    assert client.requests == []  # no model


def test_the_phone_in_the_background_says_why_it_cant():
    clip = Clipboard({})

    class Phone:
        name, label, clipboard = "phone", "phone", True

        def __init__(self):
            self.posted = []

        def post(self, **message):
            self.posted.append(message)

    phone = Phone()
    clip.devices["phone"] = phone

    async def ask():
        reading = asyncio.ensure_future(clip.read("phone"))
        await asyncio.sleep(0)
        clip._answered(phone, {"id": phone.posted[0]["id"], "error": "Only while Natro's app is in front."})
        return await reading

    with pytest.raises(ToolError, match="in front"):
        run(ask())


def test_natro_puts_text_on_a_clipboard():
    client = FakeClient(message(tool_use("t1", "put_on_clipboard", device="pc", text="12 Rustaveli Ave"),
                                stop="tool_use"), message(text("It's on your PC's clipboard.")))
    server = Server(Agent(client=client))

    async def play(pc):
        await pc.send(type="text", id="r1", text="copy that address to my clipboard")
        return await pc.next("clipboard"), await pc.next("reply")

    came, reply = run(devices(server, sharing("pc", "PC"), play=play))
    assert came == {"type": "clipboard", "text": "12 Rustaveli Ave", "from": "Natro"}
    result = client.requests[1]["messages"][-1]["content"][0]
    assert result["content"] == "Copied to the PC's clipboard: 12 Rustaveli Ave" and not result.get("is_error")
    assert reply["text"] == "It's on your PC's clipboard."


@pytest.mark.parametrize("said, expected", [
    ("send my clipboard to the phone", {"from_device": "pc", "to_device": "phone"}),
    ("OK Natro, copy the clipboard to my PC please", {"from_device": "phone", "to_device": "pc"}),
    ("send what I copied to my computer", {"from_device": "phone", "to_device": "pc"}),
    ("clipboard to phone", {"from_device": "pc", "to_device": "phone"}),
])
def test_quick_clipboard_commands(said, expected):
    assert quick.command(said, in_conversation=True) == ("copy_clipboard", expected)


@pytest.mark.parametrize("said", ["copy this to the phone", "send my clipboard", "put that on my phone"])
def test_what_isnt_clearly_the_clipboard_goes_to_a_model(said):
    assert quick.command(said, in_conversation=False) is None
