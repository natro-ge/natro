"""His Trello board as a tool (trello.py)."""
import urllib.parse

import pytest

from conftest import run
from natro_agent.tools import ToolError
from natro_agent.trello import Trello

LISTS = [{"id": "l1", "name": "Inbox / Ideas", "cards": [{"name": "Undo that", "due": None}]},
         {"id": "l2", "name": "To Do (Next, in order)",
          "cards": [{"name": f"Card {n}", "due": "2026-12-20T09:00:00.000Z" if n == 0 else None} for n in range(14)]}]


def trello():
    calls = []

    def call(method, url):
        calls.append((method, url))
        return LISTS if method == "GET" else {"id": "new"}

    t = Trello("key", "token", "9JBjaf3O", call=call)
    return {tool.name: tool for tool in t.tools()}, calls


def test_whats_next():
    tools, calls = trello()
    said = run(tools["trello_board"].run({"list": "to do"}))
    assert said.startswith("To Do (Next, in order) (14):\n- Card 0 (due 2026-12-20)")
    assert "and 2 more" in said and "Inbox" not in said
    assert "/boards/9JBjaf3O/lists?" in calls[0][1] and "token=token" in calls[0][1]
    assert tools["trello_board"].outside


def test_add_a_card_to_the_inbox_or_a_named_list():
    tools, calls = trello()
    assert run(tools["trello_add_card"].run({"name": "Trello as a tool"})) == 'Added "Trello as a tool" to Inbox / Ideas.'
    method, url = calls[-1]
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
    assert method == "POST" and query["idList"] == ["l1"] and query["name"] == ["Trello as a tool"]
    run(tools["trello_add_card"].run({"name": "x", "list": "to do"}))
    assert "idList=l2" in calls[-1][1]
    with pytest.raises(ToolError, match="no list like"):
        run(tools["trello_add_card"].run({"name": "x", "list": "nowhere"}))


def test_a_refused_token_says_so_and_not_to_use_the_browser():
    import io
    import urllib.error

    def call(method, url):
        raise urllib.error.HTTPError(url, 401, "unauthorized", {}, io.BytesIO(b"invalid token"))

    tools = {tool.name: tool for tool in Trello("k", "t", "b", call=call).tools()}
    with pytest.raises(ToolError, match="Settings window.*browser"):
        run(tools["trello_board"].run({}))
