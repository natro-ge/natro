"""Text between the clipboards of his devices: a link or a code from an SMS, with no file to make of it.

He sends it himself (the PC's tray: "Send clipboard to the phone"; the phone's quick settings tile and share sheet:
to the PC), or asks Natro ("send my clipboard to the phone", run with no model: quick.py), and she can put text she
has on a device's clipboard ("copy that link to my phone"). Text only; a picture goes as a file (files.py).

What's on a clipboard may be a password or a code, so it's never written to disk or the log (only its length). For a
device that's offline, the latest one waits in memory for KEEP_SECONDS (a code is stale after that, and an old one
would overwrite what he copied since); a restart loses it.

Android lets an app read the clipboard only while it's in front: asked for the phone's in the background, the phone
says it can't, and the tile is the way.

A device that can do this says "clipboard": true in its hello.

Device to Natro:
  {"type": "clipboard", "to": "phone", "text": "..."}   his clipboard, for the other device's
  {"type": "clipboard_text", "id": "cb1", "text": "..."}  its clipboard, as asked (clipboard_request); or
  {"type": "clipboard_text", "id": "cb1", "error": "..."}  why it can't say
Natro to device:
  {"type": "clipboard", "from": "pc", "text": "..."}    put this on the clipboard, and say so briefly; from: whose
                                                        it was ("Natro": text she put there)
  {"type": "clipboard_sent", "to": "phone", "waiting": false}  his clipboard went on; waiting: that device is
                                                        offline, and gets it if it's back within the hour
  {"type": "clipboard_failed", "to": "phone", "message": "..."}  it didn't
  {"type": "clipboard_request", "id": "cb1"}            say what's on the clipboard (clipboard_text)
"""
import asyncio
import itertools
import time

from natro_agent import log
from natro_agent.identity import KNOWN_DEVICES
from natro_agent.tools import Tool, ToolError

MAX_CHARS = 100_000
KEEP_SECONDS = 3600
# A device answers at once, unless it's busy.
ASK_SECONDS = 10
# Natro herself, as a clipboard's from (the apps show it as is, as files.SERVER).
NATRO = "Natro"


def other(name):
    """The device that isn't name."""
    return next((key for key in KNOWN_DEVICES if key != name), None)


def preview(text, most=60):
    """How a device shows what came: one line, short."""
    flat = " ".join(text.split())
    return flat if len(flat) <= most else flat[:most - 1] + "…"


class Clipboard:
    """devices: name -> device, while connected (the agent's)."""

    def __init__(self, devices):
        self.devices = devices
        self._waiting = {}  # device name -> (when, from, text): the latest for a device that was offline
        self._asked = {}  # request id -> (device, future for its text)
        self._ids = itertools.count(1)

    def tools(self):
        device = {"type": "string", "enum": list(KNOWN_DEVICES)}
        return [
            Tool(
                "copy_clipboard",
                "Copy the text on one of his devices' clipboard onto the other's (\"send my clipboard to the phone\", "
                "\"copy what I copied to the PC\"). Text only: a picture goes as a file (copy_to_device). The phone "
                "lets Natro read its clipboard only while her app is in front; the \"Clipboard to PC\" tile in its "
                "quick settings always can.",
                {"type": "object", "properties": {"from_device": device, "to_device": device},
                 "required": ["from_device", "to_device"]},
                self.copy, source="natro"),
            Tool(
                "put_on_clipboard",
                "Put text on one of his devices' clipboard, ready to paste: when he asks you to copy something you "
                "have (a link, an address, a code, what you wrote) to his clipboard, or to the phone or the PC to "
                "paste there. Exactly the text to paste, nothing around it.",
                {"type": "object", "properties": {
                    "device": {**device, "description": "Where he'll paste it: the one he names, else the one he "
                                                        "asked on."},
                    "text": {"type": "string"},
                }, "required": ["device", "text"]},
                self.put, source="natro"),
        ]

    # Natro, asked

    async def copy(self, args):
        source, target = args.get("from_device"), args.get("to_device")
        if source not in KNOWN_DEVICES or target not in KNOWN_DEVICES or source == target:
            raise ToolError(f"from_device and to_device must be two different devices: {', '.join(KNOWN_DEVICES)}.")
        text = await self.read(source)
        return self._give(target, source, text)

    async def put(self, args):
        name, text = args.get("device"), str(args.get("text") or "")
        if name not in KNOWN_DEVICES:
            raise ToolError(f"Say which device: {', '.join(KNOWN_DEVICES)}.")
        if not text.strip():
            raise ToolError("Give the text to put on the clipboard.")
        return self._give(name, NATRO, text)

    async def read(self, name):
        """What's on a device's clipboard."""
        label = KNOWN_DEVICES[name]
        device = self.devices.get(name)
        if device is None:
            raise ToolError(f"His {label} is offline right now.")
        if not getattr(device, "clipboard", False):
            raise ToolError(f"Natro's app on his {label} can't share its clipboard yet: it needs updating.")
        id = f"cb{int(time.time() * 1000):x}{next(self._ids)}"
        future = asyncio.get_running_loop().create_future()
        self._asked[id] = (device, future)
        try:
            device.post(type="clipboard_request", id=id)
            text = await asyncio.wait_for(future, ASK_SECONDS)
        except asyncio.TimeoutError:
            raise ToolError(f"His {label} didn't say what's on its clipboard.")
        finally:
            self._asked.pop(id, None)
        if not text.strip():
            raise ToolError(f"There's no text on his {label}'s clipboard.")
        return text

    def _give(self, name, source, text):
        """The text goes on a device's clipboard, now or when it's back; what to tell Natro."""
        label = KNOWN_DEVICES[name]
        if len(text) > MAX_CHARS:
            raise ToolError(f"That's {len(text):,} characters; a clipboard sent here takes at most {MAX_CHARS:,}.")
        receiver = self.devices.get(name)
        if receiver is not None and not getattr(receiver, "clipboard", False):
            raise ToolError(f"Natro's app on his {label} can't take a clipboard yet: it needs updating.")
        shown = preview(text)
        if self._deliver(name, source, text):
            return f"Copied to the {label}'s clipboard: {shown}"
        return f"The {label} is offline: it gets it on its clipboard if it's back within the hour."

    def _deliver(self, name, source, text):
        """On the device's clipboard now (True), or kept for when it's back."""
        device = self.devices.get(name)
        log.write("clipboard", event="sent" if device else "kept", to=name, chars=len(text), **{"from": source})
        if device is None:
            self._waiting[name] = (time.time(), source, text)
            return False
        self._waiting.pop(name, None)  # this one is newer
        device.post(type="clipboard", text=text, **{"from": source})
        return True

    # Devices

    def connected(self, device):
        kept = self._waiting.pop(device.name, None)
        if kept and getattr(device, "clipboard", False) and time.time() - kept[0] < KEEP_SECONDS:
            device.post(type="clipboard", text=kept[2], **{"from": kept[1]})
            log.write("clipboard", event="delivered", to=device.name, chars=len(kept[2]), **{"from": kept[1]})

    def disconnected(self, device):
        for id, (asked, future) in list(self._asked.items()):
            if asked is device and not future.done():
                future.set_exception(ToolError(f"The {device.label} disconnected."))

    def messages(self):
        return {"clipboard": self._sent, "clipboard_text": self._answered}

    def _sent(self, device, data):
        """His clipboard, sent from a device for the other one."""
        target = data.get("to") or other(device.name)
        text = data.get("text")

        def failed(message):
            device.post(type="clipboard_failed", to=target, message=message)

        if target not in KNOWN_DEVICES or target == device.name:
            return failed("A clipboard goes to his other device.")
        if not isinstance(text, str) or not text.strip():
            return failed("There's no text on the clipboard.")
        if len(text) > MAX_CHARS:
            return failed(f"That's {len(text):,} characters; at most {MAX_CHARS:,} go.")
        receiver = self.devices.get(target)
        if receiver is not None and not getattr(receiver, "clipboard", False):
            return failed(f"Natro's app on the {KNOWN_DEVICES[target]} needs updating to take it.")
        device.post(type="clipboard_sent", to=target, waiting=not self._deliver(target, device.name, text))

    def _answered(self, device, data):
        asked = self._asked.get(str(data.get("id", "")))
        if asked is None or asked[0] is not device or asked[1].done():
            return
        if data.get("error"):
            asked[1].set_exception(ToolError(str(data["error"])))
        else:
            asked[1].set_result(str(data.get("text") or ""))
