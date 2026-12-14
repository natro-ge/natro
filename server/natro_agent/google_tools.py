"""Google Calendar, Tasks, Gmail, Drive, Docs and Sheets on the owner's personal account.

Signed in once on the PC with `python -m natro_agent.google_signin` (it needs a
browser); the token it writes, tokens/google.json, goes to the same place on the
VPS. The tools are offered only when that file exists, and only for what the
token allows (Drive and Docs came later, then Gmail's drafts and labels and
Sheets: a token from before offers none of what came after it). Everything here
is personal, so a request about it goes to Sonnet. Deleting an event or a task,
sending an email, replacing text in a document and overwriting cells in a sheet
ask the owner first; a draft, a label and rows added at the end don't, as
nothing leaves and they're undone in a click.

Permissions asked for: Calendar, Tasks, reading Gmail, sending Gmail, Gmail
drafts (compose) and labels (modify: the tools only add and remove labels, never
trash or delete), reading Drive (not changing, deleting or sharing files there),
Google Docs (creating and editing documents) and Google Sheets (the same).
"""
import asyncio
import base64
import html
import io
import json
import re
from datetime import UTC, date, datetime, time, timedelta
from email.message import EmailMessage
from urllib.parse import quote

from natro_agent.config import ROOT, timezone
from natro_agent.tools import Tool, ToolError

SCOPES = [
    "https://www.googleapis.com/auth/calendar",
    "https://www.googleapis.com/auth/tasks",
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/drive.readonly",
    "https://www.googleapis.com/auth/documents",
    "https://www.googleapis.com/auth/gmail.compose",
    "https://www.googleapis.com/auth/gmail.modify",
    "https://www.googleapis.com/auth/spreadsheets",
]
DRIVE_SCOPE, DOCS_SCOPE, DRAFTS_SCOPE, LABELS_SCOPE, SHEETS_SCOPE = SCOPES[4:]
TOKEN_FILE = ROOT / "tokens" / "google.json"
CALENDAR = "https://www.googleapis.com/calendar/v3/calendars/primary"
TASKS = "https://tasks.googleapis.com/tasks/v1"
GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me"
DRIVE = "https://www.googleapis.com/drive/v3/files"
DOCS = "https://docs.googleapis.com/v1/documents"
SHEETS = "https://sheets.googleapis.com/v4/spreadsheets"
SIGN_IN_AGAIN = "Google sign-in has expired or was revoked: run `python -m natro_agent.google_signin` again."
MAX_EVENTS = 50
EMAIL_CHARS = 8000
READ_CHARS = 15000  # per read of a Drive file; start reads on
SHEET_ROWS = 200  # per read of a sheet's range
# Labels Gmail keeps for itself that a tool may add or remove. Trash and spam are left out: moving mail there
# is more than a label.
SYSTEM_LABELS = {"INBOX", "UNREAD", "STARRED", "IMPORTANT"}
PDF_PAGES = 40
# Drive's kinds of files, as Natro names them.
KINDS = {"doc": "application/vnd.google-apps.document", "sheet": "application/vnd.google-apps.spreadsheet",
         "slides": "application/vnd.google-apps.presentation", "folder": "application/vnd.google-apps.folder",
         "pdf": "application/pdf"}
KIND_NAMES = {"application/vnd.google-apps.document": "Google Doc",
              "application/vnd.google-apps.spreadsheet": "Google Sheet",
              "application/vnd.google-apps.presentation": "Google Slides", "application/vnd.google-apps.folder": "folder",
              "application/pdf": "PDF"}
# Google's own files are read as text exported from them.
EXPORTS = {"application/vnd.google-apps.document": "text/plain",
           "application/vnd.google-apps.spreadsheet": "text/csv",
           "application/vnd.google-apps.presentation": "text/plain"}


class GoogleAPI:
    """Google's REST APIs with the saved sign-in. Requests run in a thread; errors become ToolErrors."""

    def __init__(self, session, scopes=SCOPES):
        self.session = session  # a google.auth AuthorizedSession, or a fake in tests
        self.scopes = set(scopes)  # what the sign-in allows

    @classmethod
    def from_token(cls, path=TOKEN_FILE):
        from google.auth.transport.requests import AuthorizedSession
        from google.oauth2.credentials import Credentials

        # The token's own permissions: asking for more than it has would make Google refuse to refresh it.
        info = json.loads(path.read_text(encoding="utf-8"))
        scopes = info.get("scopes") or SCOPES
        return cls(AuthorizedSession(Credentials.from_authorized_user_info(info, scopes)), scopes)

    async def call(self, method, url, params=None, body=None, raw=False):
        """Google's JSON reply (raw: the bytes, for file contents)."""
        try:
            response = await asyncio.to_thread(self.session.request, method, url, params=params, json=body, timeout=30)
        except Exception as e:
            if type(e).__name__ == "RefreshError":
                raise ToolError(SIGN_IN_AGAIN)
            raise ToolError(f"Couldn't reach Google: {e}")
        if response.status_code >= 400:
            try:
                message = response.json()["error"]["message"]
            except Exception:
                message = response.text[:300]
            if response.status_code == 401:
                raise ToolError(SIGN_IN_AGAIN)
            raise ToolError(f"Google said: {message} (HTTP {response.status_code})")
        if raw:
            return response.content
        return response.json() if response.content else {}


# Times. Natro passes "2026-10-06" for a day, or "2026-10-06T15:00" for a time
# where the owner is (an explicit offset is respected too).

def parse_when(value):
    """A date, or a datetime in the owner's time zone."""
    value = value.strip()
    try:
        if "T" not in value and len(value) == 10:
            return date.fromisoformat(value)
        moment = datetime.fromisoformat(value)
    except ValueError:
        raise ToolError(f"Can't read the time {value!r}: use 2026-10-06 or 2026-10-06T15:00.")
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone())


def start_of(day):
    return datetime.combine(day, time(), tzinfo=timezone())


def as_moment(when):
    return when if isinstance(when, datetime) else start_of(when)


def event_time(field):
    """A Google event's start or end, as the owner's local date or datetime."""
    if "dateTime" in field:
        return datetime.fromisoformat(field["dateTime"]).astimezone(timezone())
    return date.fromisoformat(field["date"])


def describe_event(event):
    start, end = event_time(event["start"]), event_time(event["end"])
    if isinstance(start, datetime):
        when = f"{start:%a %d %b}, {start:%H:%M}-{end:%H:%M}"
    else:
        last = end - timedelta(days=1)
        when = f"{start:%a %d %b}, all day" + (f" until {last:%a %d %b}" if last > start else "")
    where = f" (at {event['location']})" if event.get("location") else ""
    # One day of a repeating event: its series id changes or deletes every day of it.
    series = f"; repeats, series {event['recurringEventId']}" if event.get("recurringEventId") else ""
    return f"{when}: {event.get('summary', '(no title)')}{where} [id {event['id']}{series}]"


def task_due(task):
    """The day a task is due (Tasks keeps only the date), or None."""
    return date.fromisoformat(task["due"][:10]) if task.get("due") else None


def due_field(due):
    """A task's due date as Tasks takes it: it keeps only the date."""
    day = parse_when(due)
    day = day.date() if isinstance(day, datetime) else day
    return f"{day.isoformat()}T00:00:00.000Z"


def describe_task(task):
    due = f" (due {task_due(task):%a %d %b})" if task.get("due") else ""
    done = " (done)" if task.get("status") == "completed" else ""
    return f"- {task.get('title', '(no title)')}{due}{done} [id {task['id']}]"


def repeat_rule(rule, start):
    """Google's recurrence for an RRULE ("FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR;UNTIL=20261231").

    A timed event's UNTIL must be a moment in UTC: a plain date becomes the end of that day where the owner is.
    """
    parts = [part.strip() for part in rule.strip().upper().removeprefix("RRULE:").split(";") if part.strip()]
    if not any(part.startswith("FREQ=") for part in parts) or not all("=" in part for part in parts):
        raise ToolError(f"Can't read the repeat rule {rule!r}: use an RRULE like FREQ=WEEKLY;BYDAY=MO,WE;UNTIL=20261231.")
    for i, part in enumerate(parts):
        until = re.fullmatch(r"UNTIL=(\d{8})", part)
        if until and isinstance(start, datetime):
            day = datetime.strptime(until.group(1), "%Y%m%d").date()
            last = datetime.combine(day, time(23, 59, 59), tzinfo=timezone()).astimezone(UTC)
            parts[i] = f"UNTIL={last:%Y%m%dT%H%M%SZ}"
    return ["RRULE:" + ";".join(parts)]


def event_times(start, end):
    """Google's start and end fields: all-day for dates (end exclusive), else timed (an hour by default)."""
    if isinstance(start, date) and not isinstance(start, datetime):
        last = end if isinstance(end, date) and not isinstance(end, datetime) else start
        return {"date": start.isoformat()}, {"date": (last + timedelta(days=1)).isoformat()}
    end = as_moment(end) if end else start + timedelta(hours=1)
    zone = str(timezone())
    return ({"dateTime": start.isoformat(), "timeZone": zone}, {"dateTime": end.isoformat(), "timeZone": zone})


class Google:
    def __init__(self, api):
        self.api = api

    # Calendar

    async def events(self, start=None, end=None, query=None):
        first = parse_when(start) if start else datetime.now(timezone()).date()
        if end:
            last = parse_when(end)
            until = last + timedelta(days=1) if not isinstance(last, datetime) else last
        else:
            until = first + timedelta(days=1 if start else 7)
        items = await self.event_items(as_moment(first), as_moment(until), query)
        return "\n".join(describe_event(event) for event in items) or "No events then."

    async def event_items(self, start, end, query=None, most=MAX_EVENTS):
        """Events (each day of a repeating one) from start to end (datetimes), as Google gives them."""
        params = {"timeMin": start.isoformat(), "timeMax": end.isoformat(), "singleEvents": "true",
                  "orderBy": "startTime", "maxResults": most}
        if query:
            params["q"] = query
        return (await self.api.call("GET", f"{CALENDAR}/events", params)).get("items", [])

    async def create_event(self, title, start, end=None, location=None, description=None, repeat=None):
        first = parse_when(start)
        start_field, end_field = event_times(first, parse_when(end) if end else None)
        body = {"summary": title, "start": start_field, "end": end_field}
        if location:
            body["location"] = location
        if description:
            body["description"] = description
        if repeat:
            body["recurrence"] = repeat_rule(repeat, first)
        event = await self.api.call("POST", f"{CALENDAR}/events", body=body)
        repeats = f", repeating ({body['recurrence'][0].removeprefix('RRULE:')})" if repeat else ""
        return f"Created: {describe_event(event)}{repeats}"

    async def update_event(self, event_id, title=None, start=None, end=None, location=None, description=None):
        body = {key: value for key, value in (("summary", title), ("location", location),
                                              ("description", description)) if value is not None}
        if start or end:
            old = await self.api.call("GET", f"{CALENDAR}/events/{event_id}")
            old_start, old_end = event_time(old["start"]), event_time(old["end"])
            new_start = parse_when(start) if start else old_start
            if end:
                new_end = parse_when(end)
            elif isinstance(new_start, datetime) and isinstance(old_start, datetime):
                new_end = new_start + (old_end - old_start)  # keep the length
            else:
                new_end = None
            body["start"], body["end"] = event_times(new_start, new_end)
        if not body:
            raise ToolError("Nothing to change.")
        event = await self.api.call("PATCH", f"{CALENDAR}/events/{event_id}", body=body)
        return f"Changed: {describe_event(event)}"

    async def delete_event(self, event_id):
        await self.api.call("DELETE", f"{CALENDAR}/events/{event_id}")
        return "Deleted the event."

    # Tasks (the default list, "My Tasks")

    async def task_items(self, show_completed=False):
        """His tasks as Google gives them."""
        params = {"showCompleted": "true" if show_completed else "false", "showHidden": "false", "maxResults": 100}
        return (await self.api.call("GET", f"{TASKS}/lists/@default/tasks", params)).get("items", [])

    async def tasks(self, show_completed=False):
        return "\n".join(describe_task(task) for task in await self.task_items(show_completed)) or "No tasks."

    async def tasks_done(self, start, end):
        """The tasks he finished from start to end (datetimes), as Google gives them: those he ticked off in Google's
        own apps come only with showHidden."""
        params = {"showCompleted": "true", "showHidden": "true", "completedMin": start.isoformat(),
                  "completedMax": end.isoformat(), "maxResults": 100}
        items = (await self.api.call("GET", f"{TASKS}/lists/@default/tasks", params)).get("items", [])
        return [task for task in items if task.get("completed")]

    async def add_task(self, title, due=None, notes=None):
        body = {"title": title}
        if due:
            body["due"] = due_field(due)
        if notes:
            body["notes"] = notes
        task = await self.api.call("POST", f"{TASKS}/lists/@default/tasks", body=body)
        # The first line is the reply when it's all he asked for (final); the id is for later calls.
        return f"Added the task {task.get('title', title)!r}.\n[id {task['id']}]"

    async def update_task(self, task_id, title=None, due=None, notes=None):
        body = {key: value for key, value in (("title", title), ("notes", notes)) if value is not None}
        if due:
            body["due"] = due_field(due)
        if not body:
            raise ToolError("Nothing to change.")
        task = await self.api.call("PATCH", f"{TASKS}/lists/@default/tasks/{task_id}", body=body)
        when = f", due {task_due(task):%a %d %b}" if task.get("due") else ""
        return f"Changed the task {task.get('title', title)!r}{when}."

    async def complete_task(self, task_id):
        task = await self.api.call("PATCH", f"{TASKS}/lists/@default/tasks/{task_id}", body={"status": "completed"})
        return f"Marked {task.get('title', 'the task')!r} as done."

    async def delete_task(self, task_id):
        await self.api.call("DELETE", f"{TASKS}/lists/@default/tasks/{task_id}")
        return "Deleted the task."

    # Gmail

    async def mail_items(self, query, max_results=10):
        """The newest emails matching query, as Gmail gives them (with From, Subject and Date), and its listing."""
        params = {"q": query, "maxResults": max(1, min(int(max_results), 20))}
        listing = await self.api.call("GET", f"{GMAIL}/messages", params)
        messages = await asyncio.gather(*(self.api.call(
            "GET", f"{GMAIL}/messages/{item['id']}",
            {"format": "metadata", "metadataHeaders": ["From", "Subject", "Date"]})
            for item in listing.get("messages", [])))
        return list(messages), listing

    async def search_mail(self, query="in:inbox", max_results=10):
        messages, listing = await self.mail_items(query, max_results)
        lines = []
        for message in messages:
            headers = header_map(message)
            unread = " (unread)" if "UNREAD" in message.get("labelIds", []) else ""
            lines.append(f"- From {headers.get('from', '?')}: {headers.get('subject', '(no subject)')}{unread}, "
                         f"{headers.get('date', '')} [id {message['id']}]\n  {html.unescape(message.get('snippet', ''))}")
        if not lines:
            return "No emails match."
        if listing.get("nextPageToken"):
            # Only the first ones were fetched; Gmail's count of the rest is an estimate.
            total = max(listing.get("resultSizeEstimate", 0), len(lines) + 1)
            lines.insert(0, f"The newest {len(lines)} of about {total} matching emails:")
        return "\n".join(lines)

    async def read_mail(self, message_id):
        message = await self.api.call("GET", f"{GMAIL}/messages/{message_id}", {"format": "full"})
        headers = header_map(message)
        text = body_text(message.get("payload", {})) or html.unescape(message.get("snippet", ""))
        if len(text) > EMAIL_CHARS:
            text = f"{text[:EMAIL_CHARS]}\n[cut here: the email is {len(text)} characters long]"
        return (f"From: {headers.get('from', '?')}\nTo: {headers.get('to', '?')}\nDate: {headers.get('date', '')}\n"
                f"Subject: {headers.get('subject', '')}\n\n{text}")

    async def send_mail(self, to, subject, body, reply_to=None):
        await self.api.call("POST", f"{GMAIL}/messages/send", body=await self.mail_request(to, subject, body, reply_to))
        return f"Sent the email to {to}."

    async def mail_request(self, to, subject, body, reply_to=None):
        """An email as Gmail takes it (to send, or as a draft's message): in reply_to's thread if given."""
        email = EmailMessage()
        email["To"] = to
        email["Subject"] = subject
        email.set_content(body)
        request = {}
        if reply_to:
            original = await self.api.call("GET", f"{GMAIL}/messages/{reply_to}",
                                           {"format": "metadata", "metadataHeaders": ["Message-ID", "References"]})
            headers = header_map(original)
            if headers.get("message-id"):
                email["In-Reply-To"] = headers["message-id"]
                email["References"] = f"{headers.get('references', '')} {headers['message-id']}".strip()
            request["threadId"] = original["threadId"]
        request["raw"] = base64.urlsafe_b64encode(email.as_bytes()).decode()
        return request

    async def draft_mail(self, to, subject, body, reply_to=None):
        message = await self.mail_request(to, subject, body, reply_to)
        draft = await self.api.call("POST", f"{GMAIL}/drafts", body={"message": message})
        return f"Saved a draft to {to} in Gmail's Drafts; nothing was sent.\n[draft id {draft.get('id', '?')}]"

    async def label_items(self):
        return (await self.api.call("GET", f"{GMAIL}/labels")).get("labels", [])

    async def labels(self):
        mine = sorted(label["name"] for label in await self.label_items() if label.get("type") == "user")
        return ("His labels: " + ", ".join(mine) if mine else "He has no labels of his own.") + \
            f"\nGmail's own, also allowed: {', '.join(sorted(SYSTEM_LABELS))}."

    async def label_mail(self, message_ids, add=(), remove=()):
        """Add and remove labels (by name) on emails; a label of his that doesn't exist yet is made when added."""
        if isinstance(message_ids, str):
            message_ids = [message_ids]
        add, remove = list(add or []), list(remove or [])
        if not message_ids or not (add or remove):
            raise ToolError("Give message_ids and at least one label to add or remove.")
        known = {label["name"].lower(): label for label in await self.label_items()}

        async def label_id(name, create):
            if name.upper() in SYSTEM_LABELS:
                return name.upper()
            label = known.get(name.lower())
            if label and label.get("type") == "user":
                return label["id"]
            if label or name.upper() in ("TRASH", "SPAM", "SENT", "DRAFT", "CHAT"):
                raise ToolError(f"{name!r} is Gmail's own and can't be added or removed here.")
            if not create:
                raise ToolError(f"There's no label {name!r}.")
            made = await self.api.call("POST", f"{GMAIL}/labels", body={"name": name})
            known[name.lower()] = made
            return made["id"]

        body = {"addLabelIds": [await label_id(name, True) for name in add],
                "removeLabelIds": [await label_id(name, False) for name in remove]}
        for message_id in message_ids:
            await self.api.call("POST", f"{GMAIL}/messages/{message_id}/modify", body=body)
        done = [f"added {', '.join(add)}" if add else "", f"removed {', '.join(remove)}" if remove else ""]
        count = len(message_ids)
        return f"On {count} email{'s' if count != 1 else ''}: {' and '.join(part for part in done if part)}."

    # Drive (reading) and Docs

    async def drive_search(self, query=None, kind=None, max_results=10):
        terms = ["trashed = false"]
        if query:
            quoted = query.replace("\\", "\\\\").replace("'", "\\'")
            terms.append(f"(name contains '{quoted}' or fullText contains '{quoted}')")
        if kind:
            if kind not in KINDS:
                raise ToolError(f"kind is one of: {', '.join(KINDS)}.")
            terms.append(f"mimeType = '{KINDS[kind]}'")
        params = {"q": " and ".join(terms), "pageSize": max(1, min(int(max_results), 30)),
                  "fields": "files(id,name,mimeType,modifiedTime,owners(displayName,me))"}
        if not query:
            params["orderBy"] = "modifiedTime desc"  # Drive orders word searches by relevance itself
        files = (await self.api.call("GET", DRIVE, params)).get("files", [])
        lines = []
        for item in files:
            changed = datetime.fromisoformat(item["modifiedTime"].replace("Z", "+00:00")).astimezone(timezone())
            owner = next((o for o in item.get("owners", [])), {})
            by = "" if owner.get("me", True) else f", owned by {owner.get('displayName', 'someone else')}"
            kind_name = KIND_NAMES.get(item["mimeType"], item["mimeType"].split("/")[-1])
            lines.append(f"- {item['name']} ({kind_name}, changed {changed:%a %d %b %Y}{by}) [id {item['id']}]")
        return "\n".join(lines) or "No files match."

    async def drive_read(self, file_id, start=0):
        meta = await self.api.call("GET", f"{DRIVE}/{file_id}", {"fields": "name,mimeType"})
        kind = meta["mimeType"]
        if kind in EXPORTS:
            data = await self.api.call("GET", f"{DRIVE}/{file_id}/export", {"mimeType": EXPORTS[kind]}, raw=True)
            text = data.decode("utf-8", "replace")
        elif kind.startswith("text/") or kind in ("application/json", "application/xml"):
            text = (await self.api.call("GET", f"{DRIVE}/{file_id}", {"alt": "media"}, raw=True)).decode("utf-8", "replace")
        elif kind == "application/pdf":
            text = pdf_text(await self.api.call("GET", f"{DRIVE}/{file_id}", {"alt": "media"}, raw=True))
        else:
            raise ToolError(f"Natro can't read {KIND_NAMES.get(kind, kind)} files from Drive.")
        text = text.replace("\r\n", "\n").strip()
        start = max(0, int(start))
        end = start + READ_CHARS
        if end < len(text):
            return f"{meta['name']}:\n{text[start:end]}\n[cut at character {end} of {len(text)}: read again with start={end} for more]"
        return f"{meta['name']}:\n{text[start:]}" if text[start:] else f"{meta['name']} has no more text."

    async def docs_create(self, title, text=None):
        doc = await self.api.call("POST", DOCS, body={"title": title})
        if text:
            await self.api.call("POST", f"{DOCS}/{doc['documentId']}:batchUpdate",
                                body={"requests": [{"insertText": {"location": {"index": 1}, "text": text}}]})
        return f"Created the Google Doc {title!r} [id {doc['documentId']}]."

    async def docs_append(self, document_id, text):
        await self.api.call("POST", f"{DOCS}/{document_id}:batchUpdate", body={"requests": [
            {"insertText": {"endOfSegmentLocation": {}, "text": "\n" + text}}]})
        return "Added it at the end of the document."

    async def docs_replace(self, document_id, find, replace_with):
        result = await self.api.call("POST", f"{DOCS}/{document_id}:batchUpdate", body={"requests": [
            {"replaceAllText": {"containsText": {"text": find, "matchCase": True}, "replaceText": replace_with}}]})
        changed = result.get("replies", [{}])[0].get("replaceAllText", {}).get("occurrencesChanged", 0)
        return f"Replaced {changed} place{'s' if changed != 1 else ''}." if changed else "That text isn't in the document."

    # Sheets

    async def sheets_read(self, spreadsheet_id, range=None):
        meta = await self.api.call("GET", f"{SHEETS}/{spreadsheet_id}",
                                   {"fields": "properties.title,sheets.properties(title,gridProperties)"})
        tabs = [sheet["properties"] for sheet in meta.get("sheets", [])]
        head = (f"{meta.get('properties', {}).get('title', 'The sheet')}; tabs: "
                + ", ".join(f"{tab['title']} ({tab.get('gridProperties', {}).get('rowCount', '?')} rows)" for tab in tabs))
        if not range:
            if not tabs:
                return head
            range = quote_tab(tabs[0]["title"])
        values = (await self.api.call("GET", f"{SHEETS}/{spreadsheet_id}/values/{in_url(range)}")).get("values", [])
        if not values:
            return f"{head}\n{range} is empty."
        lines = [f"{i + 1}: " + " | ".join(str(cell) for cell in row) for i, row in enumerate(values[:SHEET_ROWS])]
        more = (f"\n[only the first {SHEET_ROWS} of {len(values)} rows: read a narrower range for the rest]"
                if len(values) > SHEET_ROWS else "")
        return f"{head}\n{range} (rows numbered from the range's first):\n" + "\n".join(lines) + more

    async def sheets_create(self, title, rows=None):
        sheet = await self.api.call("POST", SHEETS, body={"properties": {"title": title}})
        if rows:
            await self.sheets_append(sheet["spreadsheetId"], "A1", rows)
        return f"Created the Google Sheet {title!r} [id {sheet['spreadsheetId']}]."

    async def sheets_append(self, spreadsheet_id, range, rows):
        result = await self.api.call("POST", f"{SHEETS}/{spreadsheet_id}/values/{in_url(range)}:append", params={
            "valueInputOption": "USER_ENTERED", "insertDataOption": "INSERT_ROWS"}, body={"values": cells(rows)})
        where = result.get("updates", {}).get("updatedRange", "")
        count = len(cells(rows))
        return f"Added {count} row{'s' if count != 1 else ''}" + (f" ({where})." if where else ".")

    async def sheets_write(self, spreadsheet_id, range, rows):
        result = await self.api.call("PUT", f"{SHEETS}/{spreadsheet_id}/values/{in_url(range)}",
                                     params={"valueInputOption": "USER_ENTERED"}, body={"values": cells(rows)})
        return f"Wrote {result.get('updatedCells', 0)} cells in {result.get('updatedRange', range)}."

    def tools(self):
        def tool(name, description, properties, run, required=(), confirm=False, changes=False, final=False):
            async def call(args):
                return await run(**args)
            return Tool(name=name, description=description, run=call, source="google", confirm=confirm,
                        changes=changes, final=final,
                        input_schema={"type": "object", "properties": properties, "required": list(required)})

        when = {"type": "string", "description": "2026-10-06 for a day, or 2026-10-06T15:00 for a time (his local time)."}
        text = {"type": "string"}
        repeat = {"type": "string", "description": "To repeat it, an RRULE: FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR;"
                  "UNTIL=20261231 (weekdays until Dec 31), FREQ=MONTHLY;COUNT=6, FREQ=YEARLY."}
        series = " For a repeating event, its own id is that one day; its series id is every day of it."
        tools = [
            tool("calendar_events", "List events in your owner's Google Calendar, from start to end (default: today "
                 "and the next 6 days; just start: that day). query searches titles and details.",
                 {"start": when, "end": when, "query": text}, self.events),
            tool("calendar_create_event", "Add an event. A day without a time makes an all-day event; a timed "
                 "event lasts an hour unless end is given. Something that recurs is one event with repeat, "
                 "never many separate events.",
                 {"title": text, "start": when, "end": when, "location": text, "description": text, "repeat": repeat},
                 self.create_event, ["title", "start"], changes=True),
            tool("calendar_update_event", "Change an event (by id from calendar_events): only the fields given. "
                 "Moving the start keeps its length unless end is given." + series,
                 {"event_id": text, "title": text, "start": when, "end": when, "location": text,
                  "description": text}, self.update_event, ["event_id"], changes=True),
            tool("calendar_delete_event", "Delete an event." + series, {"event_id": text}, self.delete_event,
                 ["event_id"], confirm=True),
            tool("tasks_list", "List your owner's Google Tasks (his to-dos).",
                 {"show_completed": {"type": "boolean"}}, self.tasks),
            tool("tasks_add", "Add a to-do to Google Tasks, optionally due on a day.",
                 {"title": text, "due": when, "notes": text}, self.add_task, ["title"], changes=True, final=True),
            tool("tasks_update", "Change a task (by id from tasks_list): only the fields given. To move it to another "
                 "day, give due.",
                 {"task_id": text, "title": text, "due": when, "notes": text}, self.update_task, ["task_id"],
                 changes=True),
            tool("tasks_complete", "Mark a task as done.", {"task_id": text}, self.complete_task, ["task_id"],
                 changes=True, final=True),
            tool("tasks_delete", "Delete a task.", {"task_id": text}, self.delete_task, ["task_id"], confirm=True),
            tool("gmail_search", "Find emails with Gmail search syntax (default \"in:inbox\"; e.g. \"is:unread\", "
                 "\"from:nino newer_than:7d\"). Shows sender, subject, date and a snippet.",
                 {"query": text, "max_results": {"type": "integer", "description": "Up to 20; default 10."}},
                 self.search_mail),
            tool("gmail_read", "Read one email (by id from gmail_search).", {"message_id": text}, self.read_mail,
                 ["message_id"]),
            tool("gmail_send", "Send an email from your owner's Gmail. To reply, give reply_to (the id of the email "
                 "you're answering) so it stays in the same thread.",
                 {"to": text, "subject": text, "body": text, "reply_to": text},
                 self.send_mail, ["to", "subject", "body"], confirm=True),
        ]
        names = {"type": "array", "items": {"type": "string"}}
        if DRAFTS_SCOPE in self.api.scopes:
            tools.append(tool("gmail_draft", "Save an email to his Gmail Drafts without sending it, for him to look "
                              "over and send himself. reply_to (an email's id) keeps it in that thread.",
                              {"to": text, "subject": text, "body": text, "reply_to": text},
                              self.draft_mail, ["to", "subject", "body"], changes=True))
        if LABELS_SCOPE in self.api.scopes:
            tools += [
                tool("gmail_labels", "List his Gmail labels.", {}, self.labels),
                tool("gmail_label", "Add or remove Gmail labels (by name) on emails (ids from gmail_search). A label "
                     "of his that doesn't exist is made. Gmail's own: remove INBOX to archive, remove UNREAD to mark "
                     "read (add it for unread), STARRED, IMPORTANT. It can't trash or delete.",
                     {"message_ids": names, "add": names, "remove": names}, self.label_mail, ["message_ids"],
                     changes=True),
            ]
        if SHEETS_SCOPE in self.api.scopes:
            a1 = {"type": "string", "description": "A1 notation: 'Sheet1!A1:D20', 'Budget!A:C', or a tab's name. "
                  "Quote a tab name with spaces: \"'Nov 2026'!A1\"."}
            rows = {"type": "array", "items": {"type": "array", "items": {}},
                    "description": "Rows of cells: [[\"Date\", \"Amount\"], [\"2026-12-07\", 15]]. A cell starting "
                    "with = is a formula."}
            tools += [
                tool("sheets_read", "Read a Google Sheet (id from drive_search): its tabs, and a range's rows "
                     f"(default: the first tab; up to {SHEET_ROWS} rows a read).",
                     {"spreadsheet_id": text, "range": a1}, self.sheets_read, ["spreadsheet_id"]),
                tool("sheets_create", "Create a Google Sheet in his Drive, optionally with rows in it.",
                     {"title": text, "rows": rows}, self.sheets_create, ["title"], changes=True),
                tool("sheets_append", "Add rows after the last row of a table in a Google Sheet (range: the table, "
                     "e.g. 'Sheet1!A:D'). Nothing there is overwritten.",
                     {"spreadsheet_id": text, "range": a1, "rows": rows}, self.sheets_append,
                     ["spreadsheet_id", "range", "rows"], changes=True),
                tool("sheets_write", "Write rows into a range of a Google Sheet, overwriting what's there.",
                     {"spreadsheet_id": text, "range": a1, "rows": rows}, self.sheets_write,
                     ["spreadsheet_id", "range", "rows"], confirm=True),
            ]
        if DRIVE_SCOPE in self.api.scopes:
            tools += [
                tool("drive_search", "Find files in his Google Drive by words in their name or text (best match "
                     "first), or without query the most recently changed. kind narrows it.",
                     {"query": text, "kind": {"type": "string", "enum": list(KINDS)},
                      "max_results": {"type": "integer", "description": "Default 10."}}, self.drive_search),
                tool("drive_read", f"Read a Drive file (by id from drive_search): Google Docs, Sheets (as CSV) and "
                     f"Slides, PDFs and text files, {READ_CHARS} characters at a time; a longer text says where it "
                     "was cut, and start reads on from there.",
                     {"file_id": text, "start": {"type": "integer"}}, self.drive_read, ["file_id"]),
            ]
        if DOCS_SCOPE in self.api.scopes:
            tools += [
                tool("docs_create", "Create a Google Doc in his Drive, optionally with text in it.",
                     {"title": text, "text": text}, self.docs_create, ["title"], changes=True),
                tool("docs_append", "Add text at the end of a Google Doc (by id from drive_search).",
                     {"document_id": text, "text": text}, self.docs_append, ["document_id", "text"], changes=True),
                tool("docs_replace", "Replace every occurrence of some text in a Google Doc (exact, case "
                     "sensitive); an empty replacement deletes it.",
                     {"document_id": text, "find": text, "replace_with": text}, self.docs_replace,
                     ["document_id", "find", "replace_with"], confirm=True),
            ]
        return tools


def in_url(range):
    """A range in a request's path: its spaces and other odd characters escaped."""
    return quote(range, safe="!:'$")


def quote_tab(title):
    """A tab's name as a range: quoted, with its own quotes doubled."""
    return "'" + title.replace("'", "''") + "'"


def cells(rows):
    """Rows as Sheets takes them: a list of lists (one row given alone is one row)."""
    if not isinstance(rows, list) or not rows:
        raise ToolError("rows is a list of rows, each a list of cells.")
    if not all(isinstance(row, list) for row in rows):
        rows = [rows]
    return [["" if cell is None else cell for cell in row] for row in rows]


def pdf_text(data):
    from pypdf import PdfReader

    try:
        reader = PdfReader(io.BytesIO(data))
        pages = [page.extract_text() or "" for page in reader.pages[:PDF_PAGES]]
    except Exception as e:
        raise ToolError(f"Couldn't read that PDF: {e}")
    more = f"\n[only the first {PDF_PAGES} of {len(reader.pages)} pages]" if len(reader.pages) > PDF_PAGES else ""
    return "\n".join(pages) + more


def header_map(message):
    return {header["name"].lower(): header["value"] for header in message.get("payload", {}).get("headers", [])}


def body_text(part):
    """The email's text: its text/plain part, or its HTML part without the tags."""
    plain = find_part(part, "text/plain")
    if plain:
        return plain.strip()
    markup = find_part(part, "text/html")
    if markup:
        markup = re.sub(r"(?is)<(script|style).*?</\1>", "", markup)
        markup = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>", "\n", markup)
        return re.sub(r"\n\s*\n+", "\n\n", html.unescape(re.sub(r"<[^>]+>", "", markup))).strip()
    return ""


def find_part(part, mime_type):
    if part.get("mimeType") == mime_type and part.get("body", {}).get("data"):
        return base64.urlsafe_b64decode(part["body"]["data"] + "==").decode("utf-8", "replace")
    for child in part.get("parts", []):
        if found := find_part(child, mime_type):
            return found
    return ""
