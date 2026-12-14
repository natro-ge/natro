"""His Trello board, by voice: "what's next on Natro?", "add a card: ...". A small tool over Trello's REST API with
his own key and token (NATRO_TRELLO_KEY, NATRO_TRELLO_TOKEN from trello.com/power-ups/admin) and one board
(NATRO_TRELLO_BOARD: its short link, as in trello.com/b/<it>/...). Off without them.

It reads the board's lists and their open cards, and adds a card (to the list he names, else the first: the inbox).
Nothing moves, archives or deletes. Card names may be text others wrote (a shared board), so its results count as
outside text (guard.py)."""
import asyncio
import json
import os
import urllib.error
import urllib.parse
import urllib.request

from natro_agent.tools import Tool, ToolError

API = "https://api.trello.com/1"
TIMEOUT_SECONDS = 15
MOST_CARDS = 12  # a list's cards, as she's shown them


def call(method, url):
    """A Trello API call, for its JSON (blocking)."""
    request = urllib.request.Request(url, method=method, headers={"Accept": "application/json", "User-Agent": "Natro"})
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
        return json.loads(response.read().decode("utf-8"))


class Trello:
    def __init__(self, key, token, board, call=call):
        self.key, self.token, self.board, self._call = key, token, board, call

    @classmethod
    def from_env(cls):
        """Trello, or None without its key, token and board."""
        key, token, board = (os.environ.get(f"NATRO_TRELLO_{name}") for name in ("KEY", "TOKEN", "BOARD"))
        return cls(key, token, board) if key and token and board else None

    async def _api(self, method, path, **params):
        query = urllib.parse.urlencode({**params, "key": self.key, "token": self.token})
        try:
            return await asyncio.to_thread(self._call, method, f"{API}{path}?{query}")
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                raise ToolError("Trello refused Natro's token, so nothing was read or added. Tell him to put a new "
                                "Trello token in the PC's Settings window (the one starting ATTA, from the Token link "
                                "beside the API key, after Allow). Don't try it in the browser instead.")
            raise ToolError(f"Trello answered {e.code}, so nothing was read or added: try again in a minute.")
        except OSError as e:
            raise ToolError(f"Trello isn't answering right now: {e}")

    async def lists(self):
        return await self._api("GET", f"/boards/{self.board}/lists", cards="open", card_fields="name,due",
                               fields="name")

    async def show(self, args):
        wanted = " ".join(str(args.get("list") or "").split()).casefold()
        out = []
        for listed in await self.lists():
            if wanted and wanted not in listed["name"].casefold():
                continue
            cards = listed.get("cards") or []
            out.append(f"{listed['name']} ({len(cards)}):")
            out += [f"- {card['name']}" + (f" (due {card['due'][:10]})" if card.get("due") else "")
                    for card in cards[:MOST_CARDS]]
            if len(cards) > MOST_CARDS:
                out.append(f"- and {len(cards) - MOST_CARDS} more")
        if not out:
            raise ToolError(f"There's no list like {args.get('list')!r} on the board.")
        return "\n".join(out)

    async def add(self, args):
        name = " ".join(str(args.get("name") or "").split())
        if not name:
            raise ToolError("Say what the card is.")
        lists = await self.lists()
        if not lists:
            raise ToolError("The board has no lists.")
        wanted = " ".join(str(args.get("list") or "").split()).casefold()
        target = next((listed for listed in lists if wanted and wanted in listed["name"].casefold()), None)
        if wanted and target is None:
            raise ToolError(f"There's no list like {args.get('list')!r}: {', '.join(l['name'] for l in lists)}.")
        target = target or lists[0]
        await self._api("POST", "/cards", idList=target["id"], name=name[:300],
                        desc=str(args.get("description") or "")[:4000], pos="top")
        return f"Added \"{name}\" to {target['name']}."

    def tools(self):
        list_field = {"type": "string", "description": "Part of a list's name (\"to do\", \"inbox\"); empty: all."}
        return [
            Tool("trello_board",
                 "His Trello board (his project plan): its lists and their open cards. For \"what's next on Natro?\", "
                 "\"what's on my board?\", \"what's in the inbox?\".",
                 {"type": "object", "properties": {"list": list_field}}, self.show, "natro", outside=True),
            Tool("trello_add_card",
                 "Add a card to his Trello board, for \"add a card: ...\", \"put ... on the board\". To the list he "
                 "names, else the first list (the inbox).",
                 {"type": "object", "properties": {
                     "name": {"type": "string", "description": "The card's title, short, in his words."},
                     "description": {"type": "string", "description": "More, if he said more; else empty."},
                     "list": list_field},
                  "required": ["name"]},
                 self.add, "natro", changes=True, final=True),
        ]
