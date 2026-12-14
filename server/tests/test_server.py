import asyncio
import json
import time
import urllib.request

import pytest
from websockets.asyncio.client import connect
from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed

from conftest import FakeClient, message, run, text, tool_use
from natro_agent.agent import Agent
from natro_agent.server import Server, health, is_yes
from natro_agent.tools import Tool

PC_TOOLS = [{"name": "force_close_app", "description": "Kill an app.", "confirm": True,
             "input_schema": {"type": "object", "properties": {"app": {"type": "string"}}, "required": ["app"]}}]
HELLO = {"type": "hello", "device": "pc", "label": "PC", "token": "secret", "tools": PC_TOOLS}


class FakeVoice:
    """Returns the scripted (georgian, english, cost) for each recording."""

    def __init__(self, *results):
        self.results = list(results)
        self.recordings = []

    def process(self, pcm, on_english=None, timing=None):
        self.recordings.append(pcm)
        if timing is not None:
            timing.update(recognize=0.5, translate=0.25, translate_first=0.125)
        georgian, english, cost = self.results.pop(0)
        if on_english and english:
            on_english(english)
        return georgian, english, cost


async def session(server, device_side):
    """Run the server on a free port and play device_side(ws, port) against it."""
    async with serve(server.handle, "127.0.0.1", 0, process_request=health) as listener:
        port = listener.sockets[0].getsockname()[1]
        async with connect(f"ws://127.0.0.1:{port}") as ws:
            return await device_side(ws, port)


async def until_reply(ws, on_confirm=None, on_tool_call=None):
    """Read messages until a reply; returns all of them. Answers confirms and tool calls as told."""
    seen = []
    while True:
        data = json.loads(await asyncio.wait_for(ws.recv(), 5))
        seen.append(data)
        if data["type"] == "confirm" and on_confirm:
            await on_confirm(data)
        elif data["type"] == "tool_call" and on_tool_call:
            await ws.send(json.dumps({"type": "tool_result", "id": data["id"], **on_tool_call(data)}))
        elif data["type"] in ("reply", "error"):
            return seen


def risky_turn():
    return FakeClient(
        message(text("I'll force close Spotify."), tool_use("t1", "pc_force_close_app", app="Spotify"), stop="tool_use"),
        message(text("Done.")),
    )


def test_typed_request_with_a_device_tool_and_a_yes_by_key():
    server = Server(Agent(client=risky_turn()), token="secret")
    calls = []

    async def device(ws, port):
        await ws.send(json.dumps(HELLO))
        welcome = json.loads(await ws.recv())
        assert welcome["type"] == "welcome" and welcome["budget"] == server.agent.ledger.budget
        await ws.send(json.dumps({"type": "text", "id": "r1", "text": "force close Spotify"}))

        async def yes(question):
            await ws.send(json.dumps({"type": "answer", "id": question["id"], "yes": True}))

        def tool(call):
            calls.append((call["name"], call["args"]))
            return {"ok": True, "result": "closed"}

        return await until_reply(ws, on_confirm=yes, on_tool_call=tool)

    seen = run(session(server, device))
    confirm = next(m for m in seen if m["type"] == "confirm")
    assert confirm["question"] == "I'll force close Spotify."
    assert calls == [("force_close_app", {"app": "Spotify"})]
    # The question showed as she wrote it; the reply, shown in its place and spoken, doesn't repeat it.
    assert "".join(m["text"] for m in seen if m["type"] == "reply_text") == "I'll force close Spotify. Done."
    assert seen[-1]["type"] == "reply" and seen[-1]["text"] == "Done."
    assert seen[-1]["spent"] >= 0 and seen[-1]["budget"] == 20


def test_spoken_request_counts_voice_cost():
    voice = FakeVoice(("ქრომი გახსენი", "Open Chrome.", 0.002))
    server = Server(Agent(client=FakeClient(message(text("I can't yet.")))), voice=voice, token="secret")

    async def device(ws, port):
        await ws.send(json.dumps(HELLO))
        await ws.recv()
        await ws.send(json.dumps({"type": "audio", "id": "r1"}))
        await ws.send(b"\x01\x00" * 1600)
        return await until_reply(ws)

    seen = run(session(server, device))
    assert [m["type"] for m in seen[:2]] == ["english", "heard"]
    assert seen[1]["georgian"] == "ქრომი გახსენი"
    assert voice.recordings == [b"\x01\x00" * 1600]
    assert abs(seen[-1]["cost"] - (0.002 + 0.000125)) < 1e-5  # the voice and Haiku


def test_dictation_only_gives_the_words_back():
    voice = FakeVoice(("ქრომი გახსენი", "Open Chrome.", 0.002))
    client = FakeClient()
    server = Server(Agent(client=client), voice=voice, token="secret")

    async def device(ws, port):
        await ws.send(json.dumps(HELLO))
        await ws.recv()
        await ws.send(json.dumps({"type": "audio", "id": "r1", "dictate": True}))
        await ws.send(b"\x01\x00" * 1600)
        while True:
            message = json.loads(await ws.recv())
            if message.get("type") == "dictated":
                return [message]

    [dictated] = run(session(server, device))
    assert dictated == {"type": "dictated", "id": "r1", "text": "Open Chrome.", "georgian": "ქრომი გახსენი"}
    assert client.requests == []  # nothing was asked of Natro


def test_spoken_no_to_a_question():
    voice = FakeVoice(("ზედმეტად ...", "Force close Spotify.", 0.001), ("ოკ ნატრო, არა", "OK Natro, no.", 0.001))
    server = Server(Agent(client=risky_turn()), voice=voice, token="secret")
    calls = []

    async def device(ws, port):
        await ws.send(json.dumps(HELLO))
        await ws.recv()
        await ws.send(json.dumps({"type": "audio", "id": "r1"}))
        await ws.send(b"request")

        async def say_no(question):
            await ws.send(json.dumps({"type": "audio", "id": "r2", "answer_to": question["id"]}))
            await ws.send(b"answer")

        return await until_reply(ws, on_confirm=say_no, on_tool_call=lambda call: calls.append(call) or {"ok": True})

    run(session(server, device))
    assert calls == []


def test_cancel_stops_a_request_and_forgets_it():
    client = risky_turn()
    client.replies[1] = message(text("Hi."))
    server = Server(Agent(client=client), token="secret")

    async def next_of(ws, kind, seen):
        while (data := json.loads(await asyncio.wait_for(ws.recv(), 5)))["type"] != kind:
            seen.append(data)
        return data

    async def device(ws, port):
        await ws.send(json.dumps(HELLO))
        await ws.recv()
        seen = []
        await ws.send(json.dumps({"type": "text", "id": "r1", "text": "force close Spotify"}))
        await next_of(ws, "confirm", seen)  # cancelled instead of answered
        await ws.send(json.dumps({"type": "cancel", "id": "r1"}))
        assert (await next_of(ws, "cancelled", seen))["id"] == "r1"
        await ws.send(json.dumps({"type": "text", "id": "r2", "text": "hello"}))
        return seen + await until_reply(ws)

    seen = run(session(server, device))
    assert not any(m["type"] in ("tool_call", "reply") and m.get("id") == "r1" for m in seen)
    assert seen[-1]["type"] == "reply" and seen[-1]["id"] == "r2" and seen[-1]["text"] == "Hi."
    # The next request starts clean: the cancelled one's unanswered tool call isn't in the conversation.
    assert [m["role"] for m in client.requests[1]["messages"]] == ["user"]


def test_wrong_token_is_refused():
    server = Server(Agent(client=FakeClient()), token="secret")

    async def device(ws, port):
        await ws.send(json.dumps({**HELLO, "token": "guess"}))
        with pytest.raises(ConnectionClosed) as closed:
            await ws.recv()
        return closed.value.rcvd.code

    assert run(session(server, device)) == 1008


def test_health_and_device_list():
    agent = Agent(client=FakeClient())
    server = Server(agent, token="secret")

    async def device(ws, port):
        await ws.send(json.dumps(HELLO))
        await ws.recv()
        body = await asyncio.to_thread(lambda: urllib.request.urlopen(f"http://127.0.0.1:{port}/health").read())
        return body, set(agent.devices), [tool.name for tool in agent.offered_tools()]

    body, devices, tools = run(session(server, device))
    # The server's own copy_clipboard and put_on_clipboard (clipboard.py), say_out_loud (aloud.py) and work_on
    # (works_on.py), then the PC's.
    assert body == b"ok\n" and devices == {"pc"} and tools == ["copy_clipboard", "put_on_clipboard", "say_out_loud",
                                                                "work_on", "pc_force_close_app"]


def test_the_picture_he_just_sent_is_there_for_a_while():
    server = Server(Agent(client=FakeClient()), token="secret")
    assert server._picture_sent() is None
    server._last_picture = (time.monotonic(), "image/png", b"png")
    assert server._picture_sent() == ("image/png", b"png")
    server._last_picture = (time.monotonic() - 3600, "image/png", b"png")
    assert server._picture_sent() is None


class Feature:
    """All that a feature can offer the server."""

    def __init__(self):
        self.asking = self.entry = self.handling = self.respond = None
        self.heard = []
        self.cancelled = False

    def tools(self):
        return [Tool("a_tool", "A feature's tool.", {"type": "object", "properties": {}}, None, "natro")]

    def connected(self, device):
        self.heard.append(("connected", device.name))

    def disconnected(self, device):
        self.heard.append(("disconnected", device.name))

    def messages(self):
        return {"a_note": self.note, "a_request": self.request}

    def note(self, device, data):
        device.post(type="noted", text=data["text"])

    async def request(self, device, data):
        device.post(type="started", id=data["id"])
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            self.cancelled = True
            raise


class HasOnlyMessages:
    def messages(self):
        return {"b_note": lambda device, data: device.post(type="b_noted")}


def test_a_feature_offers_what_it_has():
    agent = Agent(client=FakeClient())
    feature = Feature()
    server = Server(agent, token="secret", features=[feature, HasOnlyMessages()])

    async def device(ws, port):
        async def until(kind):
            while True:
                data = json.loads(await asyncio.wait_for(ws.recv(), 5))
                if data["type"] == kind:
                    return data

        await ws.send(json.dumps(HELLO))
        await ws.send(json.dumps({"type": "a_note", "text": "hello"}))
        noted = await until("noted")
        await ws.send(json.dumps({"type": "b_note"}))
        await until("b_noted")
        await ws.send(json.dumps({"type": "nobody_handles_this"}))
        await ws.send(json.dumps({"type": "a_request", "id": "f1"}))
        await until("started")
        await ws.send(json.dumps({"type": "cancel", "id": "f1"}))
        return noted, await until("cancelled")

    noted, cancelled = run(session(server, device))
    assert noted["text"] == "hello" and cancelled["id"] == "f1" and feature.cancelled
    assert [tool.name for tool in agent.own_tools] == ["copy_clipboard", "put_on_clipboard", "say_out_loud", "work_on",
                                                       "a_tool"]
    assert feature.heard == [("connected", "pc"), ("disconnected", "pc")]
    assert all(callable(given) for given in (feature.asking, feature.entry, feature.handling, feature.respond))
    assert feature.asking() is None and feature.entry() is None


def test_a_file_offered_with_no_transfers_is_refused():
    server = Server(Agent(client=FakeClient()), token="secret")

    async def device(ws, port):
        await ws.send(json.dumps(HELLO))
        await ws.send(json.dumps({"type": "file_offer", "id": "f1", "to": "phone", "name": "a", "size": 1}))
        while (data := json.loads(await asyncio.wait_for(ws.recv(), 5)))["type"] != "file_failed":
            pass
        return data

    assert run(session(server, device))["message"] == "Natro can't pass files on."


@pytest.mark.parametrize("english, yes", [
    ("Yes.", True), ("OK Natro, yes.", True), ("Yeah, go ahead.", True), ("Sure, do it.", True),
    ("OK Natro, no.", False), ("No, don't.", False), ("Wait.", False), ("Hmm.", False), ("", False),
])
def test_spoken_answers(english, yes):
    assert is_yes(english) is yes
