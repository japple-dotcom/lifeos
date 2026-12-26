"""Google Tasks, Calendar and Gmail through the official Google API client.

Run scripts/google_auth.py once to create the token file.
"""
from __future__ import annotations

import base64
import time
from datetime import datetime, timedelta
from email.message import EmailMessage
from zoneinfo import ZoneInfo

UK = ZoneInfo("Europe/London")
HANDLED_LABEL = "Life OS/Handled"
DEFAULT_LIST = "@default"  # each person's main Google Tasks list ("My Tasks"); Gemini adds to-dos here

# v0.27: each request gives up after HTTP_TIMEOUT seconds (the client's own default is 60, all while that service's
# lock is held); reads and other repeatable requests are tried once more on 5xx, 429 and dropped connections, after
# the client's back-off (about a second). Adds, sends and deletes are never retried: a lost reply could otherwise do
# them twice.
HTTP_TIMEOUT = 20
RETRIES = 1
BATCH_SIZE = 50  # requests per batch (Google allows more; a household has a dozen lists)
LOOKUP_RETRY_SECONDS = 30  # after Google failed to give the list names, ask again no sooner than this


class NoList(list):
    """v0.27: "there's no such list in Google Tasks", an empty answer that wasn't read from Google. Life OS tells it
    apart from a list that was read and is empty, so "every list failed" still means Google couldn't be reached."""

TASKS_SCOPE = "https://www.googleapis.com/auth/tasks"
CALENDAR_SCOPE = "https://www.googleapis.com/auth/calendar"
GMAIL_SCOPE = "https://www.googleapis.com/auth/gmail.modify"  # read, label, draft; sending still needs approval
DRIVE_FILE_SCOPE = "https://www.googleapis.com/auth/drive.file"  # only files Life OS makes: the spreadsheet copy
BASE_SCOPES = [TASKS_SCOPE, CALENDAR_SCOPE, DRIVE_FILE_SCOPE]
SCOPES = BASE_SCOPES + [GMAIL_SCOPE]  # everything; each person chooses whether to include Gmail


def _a1(title: str) -> str:
    return "'" + title.replace("'", "''") + "'"


def _authorized_http(creds):
    """What build() makes for itself, but with a shorter timeout."""
    import google_auth_httplib2
    import httplib2

    http = httplib2.Http(timeout=HTTP_TIMEOUT)
    try:  # as googleapiclient's own build_http(): 308 means "resume upload" to Google, not a redirect
        http.redirect_codes = http.redirect_codes - {308}
    except AttributeError:
        pass
    return google_auth_httplib2.AuthorizedHttp(creds, http=http)


def _again(request):
    """A request that's safe to repeat (a read, or a patch that sets the same values)."""
    return request.execute(num_retries=RETRIES)


def _status(e) -> int | None:
    return getattr(getattr(e, "resp", None), "status", None)


def _transient(e) -> bool:
    """Worth one more try: Google busy or rate-limiting, or the connection dropped or timed out."""
    status = _status(e)
    if status is not None:
        return status == 429 or status >= 500
    return isinstance(e, (OSError, TimeoutError)) or type(e).__name__ in ("ServerNotFoundError", "RemoteDisconnected")


def _task_view(t: dict) -> dict:
    return {"id": t["id"], "title": t.get("title", ""), "notes": t.get("notes", ""),
            "due": (t.get("due") or "")[:10], "status": t.get("status")}


def load_credentials(token_file: str):
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    creds = Credentials.from_authorized_user_file(token_file)  # keeps the scopes that person granted
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
        with open(token_file, "w") as f:
            f.write(creds.to_json())
    return creds


class Google:
    def __init__(self, token_file: str, calendar_id: str = "primary", services: dict | None = None):
        """services lets tests inject fakes: {'tasks': ..., 'calendar': ..., 'gmail': ...}."""
        self.calendar_id = calendar_id
        if services is None:
            from googleapiclient.discovery import build

            creds = load_credentials(token_file)
            granted = set(creds.scopes or [])
            def make(api: str, version: str):
                return build(api, version, http=_authorized_http(creds), cache_discovery=False)

            services = {
                "tasks": make("tasks", "v1"),
                "calendar": make("calendar", "v3"),
                "gmail": make("gmail", "v1") if GMAIL_SCOPE in granted else None,
                "sheets": make("sheets", "v4") if DRIVE_FILE_SCOPE in granted else None,
            }
        self.tasks_api = services["tasks"]
        self.cal_api = services["calendar"]
        self.gmail_api = services.get("gmail")
        self.sheets_api = services.get("sheets")
        self._list_ids: dict[str, str] = {}
        self._lists_at: float | None = None  # when the list names were last looked up
        self._lookup_failed: tuple[float, Exception] | None = None  # when and why the last look-up failed

    # ---------- Sheets: the spreadsheet copy (drive.file reaches only the files Life OS made) ----------
    def has_sheets(self) -> bool:
        return self.sheets_api is not None

    def sheet_create(self, title: str) -> dict:
        body = {"properties": {"title": title, "locale": "en_GB", "timeZone": "Europe/London"},
                "sheets": [{"properties": {"title": "About", "gridProperties": {"frozenRowCount": 1}}}]}
        r = self.sheets_api.spreadsheets().create(body=body, fields="spreadsheetId,spreadsheetUrl").execute()
        return {"id": r["spreadsheetId"], "url": r["spreadsheetUrl"]}

    def sheet_write(self, sheet_id: str, tabs: dict[str, list[list]]) -> None:
        """Each tab replaced by its rows (the first row is the header, frozen); tabs are added and grown as needed.
        Values go in as typed (RAW), so text starting with = is never taken for a formula."""
        api = self.sheets_api.spreadsheets()
        meta = _again(api.get(spreadsheetId=sheet_id, fields="sheets.properties(sheetId,title,gridProperties)"))
        have = {sh["properties"]["title"]: sh["properties"] for sh in meta.get("sheets", [])}
        requests = []
        for title, rows in tabs.items():
            need_rows, need_cols = max(len(rows) + 20, 100), max(max((len(r) for r in rows), default=1), 10)
            props = have.get(title)
            if props is None:
                requests.append({"addSheet": {"properties": {"title": title, "gridProperties": {
                    "rowCount": need_rows, "columnCount": need_cols, "frozenRowCount": 1}}}})
                continue
            grid = props.get("gridProperties", {})
            if grid.get("rowCount", 0) < len(rows) or grid.get("columnCount", 0) < need_cols:
                requests.append({"updateSheetProperties": {"properties": {"sheetId": props["sheetId"], "gridProperties": {
                    "rowCount": max(grid.get("rowCount", 0), need_rows), "columnCount": max(grid.get("columnCount", 0), need_cols)}},
                    "fields": "gridProperties(rowCount,columnCount)"}})
        if requests:
            api.batchUpdate(spreadsheetId=sheet_id, body={"requests": requests}).execute()
        api.values().batchClear(spreadsheetId=sheet_id, body={"ranges": [_a1(t) for t in tabs]}).execute()
        data = [{"range": f"{_a1(t)}!A1", "values": rows} for t, rows in tabs.items() if rows]
        if data:
            api.values().batchUpdate(spreadsheetId=sheet_id, body={"valueInputOption": "RAW", "data": data}).execute()

    # ---------- Tasks ----------
    LIST_NAMES_SECONDS = 300

    def _list_id(self, name: str, create: bool = False) -> str | None:
        """The list's id, or None when there's no such list. v0.27: only adding to a list makes it (create=True);
        reading never does, so a list the person deleted stays deleted and reads of it are empty. A name not seen is
        looked up again (at most every 5 minutes), so a list made in Google Tasks meanwhile is found, not made twice."""
        if name == DEFAULT_LIST:  # the person's main list, whatever it's called (where Gemini adds to-dos)
            return DEFAULT_LIST
        key = name.lower()
        if key not in self._list_ids and (self._lists_at is None
                                          or time.monotonic() - self._lists_at > self.LIST_NAMES_SECONDS):
            failed = self._lookup_failed
            if failed and time.monotonic() - failed[0] < LOOKUP_RETRY_SECONDS:
                raise failed[1]  # Google just failed this: don't wait on it again for every list
            try:
                items = _again(self.tasks_api.tasklists().list(maxResults=100)).get("items", [])
            except Exception as e:
                self._lookup_failed = (time.monotonic(), e)
                raise
            self._lookup_failed = None
            self._list_ids = {tl["title"].lower(): tl["id"] for tl in items}
            self._lists_at = time.monotonic()
        if key not in self._list_ids:
            if not create:
                return None
            created = self.tasks_api.tasklists().insert(body={"title": name}).execute()
            self._list_ids[key] = created["id"]
        return self._list_ids[key]

    def _existing(self, list_name: str) -> str:
        lid = self._list_id(list_name)
        if lid is None:
            raise ValueError(f"There's no list called {list_name} in Google Tasks any more.")
        return lid

    def list_names(self) -> list[str]:
        res = _again(self.tasks_api.tasklists().list(maxResults=100))
        return [tl["title"] for tl in res.get("items", [])]

    def add_task(self, list_name: str, title: str, notes: str = "", due: str | None = None) -> dict:
        """Adds a task, unless an open task with the same title is already on the list."""
        wanted = " ".join(title.lower().split())
        for t in self.list_tasks(list_name):
            if " ".join(t["title"].lower().split()) == wanted:
                return {**t, "duplicate": True}
        body = {"title": title}
        if notes:
            body["notes"] = notes
        if due:  # YYYY-MM-DD; Google Tasks stores the date part only
            body["due"] = f"{due}T00:00:00.000Z"
        return self.tasks_api.tasks().insert(tasklist=self._list_id(list_name, create=True), body=body).execute()

    def _forget_list_on_404(self, e) -> None:
        """A list deleted or renamed in Google Tasks: look the names up again next time."""
        if _status(e) == 404:
            self._list_ids = {}
            self._lists_at = None

    def list_tasks(self, list_name: str, include_completed: bool = False) -> list[dict]:
        lid = self._list_id(list_name)
        if lid is None:
            return NoList()
        try:
            res = _again(self.tasks_api.tasks().list(
                tasklist=lid, showCompleted=include_completed, maxResults=100))
        except Exception as e:
            self._forget_list_on_404(e)
            raise
        return [_task_view(t) for t in res.get("items", [])]

    def list_tasks_many(self, list_names: list[str]) -> dict:
        """v0.27: several lists in one batch request: one round trip to Google instead of one per list. Each name
        maps to its open tasks (as list_tasks gives them) or to the error that list gave."""
        out: dict = {}
        ids: dict[str, str] = {}
        for name in dict.fromkeys(list_names):  # in order, each once
            try:
                lid = self._list_id(name)
            except Exception as e:
                out[name] = e
                continue
            if lid is None:
                out[name] = NoList()  # no such list (yet): nothing in it, and nothing was read
            else:
                ids[name] = lid
        names = list(ids)
        for start in range(0, len(names), BATCH_SIZE):
            chunk = names[start:start + BATCH_SIZE]
            got: dict = {}
            whole_batch_failed = False
            for attempt in (1, 2):
                got = {}

                def done(request_id, response, exception, got=got):
                    got[request_id] = exception if exception is not None else response
                batch = self.tasks_api.new_batch_http_request(callback=done)
                for i, name in enumerate(chunk):
                    batch.add(self.tasks_api.tasks().list(tasklist=ids[name], showCompleted=False, maxResults=100),
                              request_id=str(i))
                try:
                    batch.execute()
                    break
                except Exception as e:  # the batch as a whole failed: once more if it might pass, else every list fails
                    if attempt == 1 and _transient(e):
                        time.sleep(1)
                        continue
                    got = {str(i): e for i in range(len(chunk))}
                    whole_batch_failed = True
                    break
            for i, name in enumerate(chunk):
                res = got.get(str(i))
                if isinstance(res, Exception) and not whole_batch_failed and _transient(res):
                    try:  # one list Google was busy with: that one again, on its own (with retries)
                        out[name] = self.list_tasks(name)
                        continue
                    except Exception as e:
                        res = e
                if res is None:
                    res = RuntimeError(f"No answer from Google for the list {name}")
                if isinstance(res, Exception):
                    self._forget_list_on_404(res)
                    out[name] = res
                else:
                    out[name] = [_task_view(t) for t in res.get("items", [])]
        return out

    def list_changed(self, list_name: str, since_iso: str) -> list[dict]:
        """Tasks changed since a moment (RFC 3339), including ticked-off and deleted ones."""
        out, token = [], None
        lid = self._list_id(list_name)
        if lid is None:
            return out
        while True:
            try:
                res = _again(self.tasks_api.tasks().list(
                    tasklist=lid, showCompleted=True, showHidden=True, showDeleted=True,
                    updatedMin=since_iso, maxResults=100, pageToken=token))
            except Exception as e:
                self._forget_list_on_404(e)
                raise
            out += [{"id": t["id"], "title": t.get("title", ""), "notes": t.get("notes", ""),
                     "due": (t.get("due") or "")[:10], "status": t.get("status"), "deleted": bool(t.get("deleted"))}
                    for t in res.get("items", [])]
            token = res.get("nextPageToken")
            if not token or len(out) >= 500:
                return out

    def update_task(self, list_name: str, task_id: str, title: str | None = None, notes: str | None = None,
                    due: str | None = None) -> dict:
        body = {k: v for k, v in (("title", title), ("notes", notes)) if v is not None}
        if due is not None:
            body["due"] = f"{due}T00:00:00.000Z" if due else None
        return _again(self.tasks_api.tasks().patch(tasklist=self._existing(list_name), task=task_id, body=body))

    def complete_task(self, list_name: str, task_id: str) -> dict:
        return _again(self.tasks_api.tasks().patch(
            tasklist=self._existing(list_name), task=task_id, body={"status": "completed"}))

    def delete_task(self, list_name: str, task_id: str) -> None:
        self.tasks_api.tasks().delete(tasklist=self._existing(list_name), task=task_id).execute()

    def delete_list(self, list_name: str) -> None:
        """Only for a list Life OS made for itself (the live test's own list); never the person's lists."""
        if list_name == DEFAULT_LIST:
            raise ValueError("Life OS never deletes the main list.")
        list_id = self._list_id(list_name)
        if list_id is None:
            return
        self.tasks_api.tasklists().delete(tasklist=list_id).execute()
        self._list_ids.pop(list_name.lower(), None)

    def move_task_due(self, list_name: str, task_id: str, due: str) -> dict:
        return _again(self.tasks_api.tasks().patch(
            tasklist=self._existing(list_name), task=task_id, body={"due": f"{due}T00:00:00.000Z"}))

    # ---------- Calendar ----------
    @property
    def has_gmail(self) -> bool:
        return self.gmail_api is not None

    def _gmail(self):
        if self.gmail_api is None:
            raise RuntimeError("This person has not given Life OS access to their Gmail.")
        return self.gmail_api

    def events(self, days: int = 1, start: datetime | None = None, calendar_id: str | None = None) -> list[dict]:
        # Days run midnight to midnight UK time (correct in both GMT and BST).
        start = start or datetime.now(UK).replace(hour=0, minute=0, second=0, microsecond=0)
        end = start + timedelta(days=days)
        # v0.27: times come back in UK time whatever the calendar's own setting, and long windows are read to the
        # end (only the first 100 events used to come back, so busy/free over weeks could miss things)
        items, token = [], None
        while True:
            res = _again(self.cal_api.events().list(
                calendarId=calendar_id or self.calendar_id, timeMin=start.isoformat(), timeMax=end.isoformat(),
                singleEvents=True, orderBy="startTime", maxResults=250, timeZone="Europe/London", pageToken=token))
            items += res.get("items", [])
            token = res.get("nextPageToken")
            if not token or len(items) >= 1000:
                break
        return [
            {"id": e["id"], "uid": e.get("iCalUID", e["id"]),
             "summary": e.get("summary", ""), "location": e.get("location", ""),
             "start": e["start"].get("dateTime", e["start"].get("date")),
             "end": e["end"].get("dateTime", e["end"].get("date")),
             "description": (e.get("description") or "")[:500]}
            for e in items
        ]

    def add_event(self, summary: str, start: str, end: str, description: str = "", location: str = "",
                  calendar_id: str | None = None) -> dict:
        """start/end: ISO datetime (2026-12-01T09:00:00) or date (2026-12-01) for all-day."""
        def when(v: str) -> dict:
            return {"date": v} if len(v) == 10 else {"dateTime": v, "timeZone": "Europe/London"}

        body = {"summary": summary, "start": when(start), "end": when(end)}
        if description:
            body["description"] = description
        if location:
            body["location"] = location
        return self.cal_api.events().insert(calendarId=calendar_id or self.calendar_id, body=body).execute()

    def delete_event(self, event_id: str, calendar_id: str | None = None) -> None:
        """Only for entries Life OS made itself (a trip's "Away" entry, a booked admin hour)."""
        self.cal_api.events().delete(calendarId=calendar_id or self.calendar_id, eventId=event_id).execute()

    # ---------- Gmail ----------
    def search_mail(self, query: str, limit: int = 15) -> list[dict]:
        res = _again(self._gmail().users().messages().list(userId="me", q=query, maxResults=limit))
        out = []
        for m in res.get("messages", []):
            full = _again(self._gmail().users().messages().get(
                userId="me", id=m["id"], format="metadata", metadataHeaders=["From", "Subject", "Date"]))
            headers = {h["name"]: h["value"] for h in full.get("payload", {}).get("headers", [])}
            out.append({
                "id": m["id"], "thread_id": full.get("threadId"),
                "from": headers.get("From", ""), "subject": headers.get("Subject", ""),
                "date": headers.get("Date", ""), "snippet": full.get("snippet", ""),
                "link": f"https://mail.google.com/mail/u/0/#all/{m['id']}",
            })
        return out

    def _label_id(self, name: str) -> str:
        if not hasattr(self, "_labels"):
            self._labels = {}
        if name not in self._labels:
            labels = _again(self._gmail().users().labels().list(userId="me")).get("labels", [])
            found = next((lb["id"] for lb in labels if lb["name"] == name), None)
            if not found:
                found = self._gmail().users().labels().create(
                    userId="me", body={"name": name, "labelListVisibility": "labelShow",
                                       "messageListVisibility": "show"}).execute()["id"]
            self._labels[name] = found
        return self._labels[name]

    def mark_handled(self, message_ids: list[str]) -> int:
        """Labels emails 'Life OS/Handled' so later inbox checks skip them. Leaves them unread."""
        if not message_ids:
            return 0
        self._gmail().users().messages().batchModify(
            userId="me", body={"ids": list(message_ids)[:1000], "addLabelIds": [self._label_id(HANDLED_LABEL)]}
        ).execute()
        return len(message_ids)

    def relabel(self, message_ids: list[str], add: tuple = (), remove: tuple = ()) -> int:
        """Adds and removes labels by name (e.g. the person's "Life OS" label becomes "Life OS/Added")."""
        if not message_ids:
            return 0
        body: dict = {"ids": list(message_ids)[:1000]}
        if add:
            body["addLabelIds"] = [self._label_id(n) for n in add]
        if remove:
            body["removeLabelIds"] = [self._label_id(n) for n in remove]
        self._gmail().users().messages().batchModify(userId="me", body=body).execute()
        return len(message_ids)

    def message_text(self, message_id: str, limit: int = 12000) -> str:
        """The plain text of an email (HTML-only emails are reduced to text)."""
        import re as _re
        full = _again(self._gmail().users().messages().get(userId="me", id=message_id, format="full"))

        def walk(part, want):
            if part.get("mimeType") == want and part.get("body", {}).get("data"):
                return base64.urlsafe_b64decode(part["body"]["data"]).decode("utf-8", "replace")
            for sub in part.get("parts", []) or []:
                found = walk(sub, want)
                if found:
                    return found
            return ""
        payload = full.get("payload", {})
        text = walk(payload, "text/plain")
        if not text:
            html = walk(payload, "text/html")
            text = _re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", html, flags=_re.S | _re.I)
            text = _re.sub(r"<br\s*/?>|</p>|</tr>|</li>", "\n", text, flags=_re.I)
            text = _re.sub(r"<[^>]+>", " ", text)
            text = _re.sub(r"&nbsp;", " ", text)
            text = _re.sub(r"[ \t]+", " ", text)
        return text.strip()[:limit]

    def get_draft(self, draft_id: str) -> dict:
        d = _again(self._gmail().users().drafts().get(userId="me", id=draft_id, format="full"))
        payload = d.get("message", {}).get("payload", {})
        headers = {h["name"].lower(): h["value"] for h in payload.get("headers", [])}

        def text_of(part) -> str:
            if part.get("mimeType") == "text/plain" and part.get("body", {}).get("data"):
                return base64.urlsafe_b64decode(part["body"]["data"]).decode("utf-8", "replace")
            for sub in part.get("parts", []) or []:
                found = text_of(sub)
                if found:
                    return found
            return ""

        return {"to": headers.get("to", ""), "subject": headers.get("subject", ""), "body": text_of(payload)}

    def create_draft(self, to: str, subject: str, body: str, thread_id: str | None = None) -> dict:
        msg = EmailMessage()
        if to:  # a draft can be left without a recipient (the person adds it in Gmail)
            msg["To"] = to
        msg["Subject"] = subject
        msg.set_content(body)
        raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
        message = {"raw": raw}
        if thread_id:
            message["threadId"] = thread_id
        return self._gmail().users().drafts().create(userId="me", body={"message": message}).execute()

    def send_email(self, to: str, subject: str, body: str, thread_id: str | None = None) -> dict:
        """Sends straight away (only ever called after the person tapped Send on the exact text).
        Returns the sent message, including its threadId so replies can be spotted."""
        d = self.create_draft(to, subject, body, thread_id)
        return self.send_draft(d["id"])

    def thread_messages(self, thread_id: str) -> list[dict]:
        t = _again(self._gmail().users().threads().get(userId="me", id=thread_id, format="metadata",
                                                       metadataHeaders=["From", "Date", "Subject"]))
        out = []
        for m in t.get("messages", []):
            headers = {h["name"]: h["value"] for h in m.get("payload", {}).get("headers", [])}
            out.append({"id": m["id"], "from": headers.get("From", ""), "date": headers.get("Date", ""),
                        "subject": headers.get("Subject", ""), "snippet": m.get("snippet", ""),
                        "labels": m.get("labelIds", [])})
        return out

    def draft_exists(self, draft_id: str) -> bool:
        """False once the draft has been sent or deleted in Gmail."""
        from googleapiclient.errors import HttpError
        try:
            _again(self._gmail().users().drafts().get(userId="me", id=draft_id, format="minimal"))
            return True
        except HttpError as e:
            if getattr(getattr(e, "resp", None), "status", None) == 404:
                return False
            raise

    def delete_draft(self, draft_id: str) -> None:
        from googleapiclient.errors import HttpError
        try:
            self._gmail().users().drafts().delete(userId="me", id=draft_id).execute()
        except HttpError as e:
            if getattr(getattr(e, "resp", None), "status", None) != 404:
                raise

    def send_draft(self, draft_id: str) -> dict:
        return self._gmail().users().drafts().send(userId="me", body={"id": draft_id}).execute()
