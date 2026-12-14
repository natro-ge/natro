"""The real tool catalog, as Natro offers it, with every tool's run replaced by a recorder.

Used by the golden tests (test_golden.py). The flags (confirm, changes, final) are the real
ones, so a tool added or changed anywhere shows up here. The PC's tools come from
desktop/tools.json, which the desktop app's tests keep the same as what it offers; the phone's are
read from the Kotlin source, which is where they are defined.
"""
import json
import re
from dataclasses import replace
from pathlib import Path
from unittest.mock import MagicMock

from natro_agent.aloud import Aloud
from natro_agent.briefing import Briefing
from natro_agent.cards import Cards
from natro_agent.convert import Converter
from natro_agent.dryrun import DryRunDevice
from natro_agent.finance import Finance, FinanceAPI
from natro_agent.fitness import Fitness
from natro_agent.files import Transfers
from natro_agent.history import History
from natro_agent.jobs import Jobs
from natro_agent.open_items import OpenItems
from natro_agent.google_tools import SCOPES, Google
from natro_agent.memory import Memory
from natro_agent.pdf import PdfTools
from natro_agent.notes import Notes
from natro_agent.pending import PendingRequests
from natro_agent.place_actions import PlaceActions
from natro_agent.places import Places
from natro_agent.planning import Planning
from natro_agent.people import People
from natro_agent.reminders import Reminders
from natro_agent.routines import Routines
from natro_agent.sending import Sending
from natro_agent.spotify import Spotify
from natro_agent.travel import Travel
from natro_agent.watchers import Watchers
from natro_agent.weather import Weather
from natro_agent.webpage import WebPage
from natro_agent.websearch import WebSearch
from natro_agent.works_on import WorksOn

PHONE_TOOLS_KT = Path(__file__).resolve().parents[2] / "android/app/src/main/java/dev/natro/PhoneTools.kt"
PC_TOOLS_JSON = Path(__file__).resolve().parents[2] / "desktop/tools.json"


def own_tools(folder):
    """Natro's own tools, the server's (files between devices, saying out loud, where she works), and the cloud ones
    (Google, Spotify), signed in."""
    google_api = MagicMock(scopes=SCOPES)  # signed in with every permission, so Drive and Docs are offered
    search = WebSearch(key="tvly-test", post=lambda url, body, key: {"results": []})
    transfers = Transfers(folder / "transfers", {})
    converter = Converter(transfers)
    return (Memory(folder / "memory").tools() + Notes(folder / "notes").tools() + search.tools()
            + WebPage(get=MagicMock()).tools() + History(folder / "logs").tools()
            + Travel(key="maps-key", home="Home", post=MagicMock()).tools()
            + transfers.tools() + converter.tools() + PdfTools(converter).tools() + PendingRequests(folder / "pending.json", {}).tools()
            + Reminders(folder / "reminders.json", {}).tools() + Weather(home="Tbilisi", get=MagicMock()).tools()
            + Briefing().tools() + Jobs().tools() + OpenItems().tools()
            + Routines(folder / "routines.json").tools()
            + Watchers(folder / "watchers.json", {}, google=MagicMock()).tools() + Aloud({}).tools()
            + WorksOn({}).tools() + People(folder / "people.md").tools() + Sending(People(folder / "people.md"), {}).tools()
            + Places(folder / "places.json", {}, key="maps-key", get=MagicMock()).tools()
            + PlaceActions(folder / "place_actions.json", Places(folder / "places.json", {})).tools()
            + Cards(folder / "cards", {}).tools()
            + Finance(FinanceAPI(token="test", get=MagicMock())).tools() + Fitness().tools()
            + Google(google_api).tools() + Planning(Google(google_api)).tools() + Spotify(MagicMock()).tools())


def pc_specs():
    """The PC's tool descriptions, all of them (the screen's and his Edge's too), from desktop/tools.json."""
    return json.loads(PC_TOOLS_JSON.read_text(encoding="utf-8"))


def phone_specs():
    """The phone's tool descriptions, read from PhoneTools.kt: name, confirm, final, hidden."""
    source = PHONE_TOOLS_KT.read_text(encoding="utf-8")
    start = source.index("private val tools = listOf(")
    end = source.index("/** The tools as the hello describes them. */")
    pieces = re.split(r'\n\s*Tool\("', source[start:end])[1:]
    specs = []
    for piece in pieces:
        flags = {flag: f"{flag} = true" in piece for flag in ("confirm", "final", "hidden")}
        specs.append({"name": re.match(r"[a-z_]+", piece).group(), "description": "A phone tool.",
                      "input_schema": {"type": "object", "properties": {}, "required": []}, **flags})
    return specs


def recorded(tools, calls):
    """The same tools, each appending (name, args) to calls instead of running."""
    def recorder(name):
        async def run(args):
            calls.append((name, args))
            return f"Done ({name})."
        return run
    return [replace(tool, run=recorder(tool.name)) for tool in tools]


class Recording(DryRunDevice):
    """A device whose tools are the real ones' descriptions; calls gets (full tool name, args) for each run."""

    def __init__(self, name, label, specs, calls):
        super().__init__(name, label, specs)
        self.all_calls = calls

    async def _run(self, tool, args):
        self.all_calls.append((f"{self.name}_{tool}", args))
        return f"Done ({self.name}_{tool})."


def catalog(folder, calls):
    """(Natro's own tools, the PC device, the phone device); every run is recorded in calls."""
    return (recorded(own_tools(folder), calls), Recording("pc", "PC", pc_specs(), calls),
            Recording("phone", "phone", phone_specs(), calls))


def all_tools(folder):
    own, pc, phone = catalog(folder, [])
    return own + pc.tools() + phone.tools()
