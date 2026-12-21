"""A small in-memory stand-in for Google's sign-in and Calendar APIs, for tests."""

import itertools
import json
from datetime import datetime, timezone
from urllib.parse import parse_qs, unquote

import httpx2


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


MANAGE = "https://www.googleapis.com/auth/calendar.calendars"
COLOR = "https://www.googleapis.com/auth/calendar.calendarlist"


class FakeGoogle:
    def __init__(self, email="parent@example.com"):
        self.email = email
        self.calendars: dict[str, dict] = {}
        self.events: dict[str, dict[str, dict]] = {}  # calendar id -> event id -> event
        self.seq = 0  # bumps on every change; sync tokens are "tok-<seq>"
        self.change_seq: dict[tuple[str, str], int] = {}
        self.access_token = "access-1"
        self.refresh_token = "refresh-secret-1"
        self.revoked = False
        # When set, only this client ID and secret pair is accepted (like Google's invalid_client).
        self.client: tuple[str, str] | None = None
        self.redirects: list[str] = []  # the redirect_uri of each sign-in code trade
        self.expire_sync_tokens = False
        self.clock: datetime | None = None  # set to control "updated" times
        self.requests: list[tuple[str, str]] = []
        self.list_params: list[dict] = []  # the query of each events list call
        # What the person allows at sign-in; take out MANAGE to act like an older connection.
        self.granted = ["openid", "email", "https://www.googleapis.com/auth/calendar.readonly",
                        "https://www.googleapis.com/auth/calendar.events", MANAGE, COLOR]
        self._ids = itertools.count(1)
        self.add_calendar("parent@example.com", "Parent", primary=True)

    # ----- setup helpers -----

    def now(self) -> datetime:
        return self.clock or datetime.now(timezone.utc)

    def add_calendar(self, cal_id, name, primary=False, role="owner", color="#9fe1e7"):
        self.calendars[cal_id] = {"id": cal_id, "summary": name, "primary": primary,
                                  "accessRole": role, "backgroundColor": color}
        self.events.setdefault(cal_id, {})

    def put_event(self, cal_id, **body) -> dict:
        """Create or replace an event as if someone changed it in Google."""
        event_id = body.pop("id", None) or f"g{next(self._ids)}"
        existing = self.events[cal_id].get(event_id, {})
        event = {**existing, **body, "id": event_id, "status": body.get("status", "confirmed")}
        self._touch(cal_id, event)
        self.events[cal_id][event_id] = event
        return event

    def cancel_event(self, cal_id, event_id):
        event = self.events[cal_id][event_id]
        event["status"] = "cancelled"
        self._touch(cal_id, event)

    def live_events(self, cal_id) -> list[dict]:
        return [e for e in self.events[cal_id].values() if e["status"] != "cancelled"]

    def _touch(self, cal_id, event):
        self.seq += 1
        event["updated"] = iso(self.now())
        self.change_seq[(cal_id, event["id"])] = self.seq

    # ----- HTTP -----

    def transport(self) -> httpx2.MockTransport:
        return httpx2.MockTransport(self.handle)

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        host, path, method = request.url.host, request.url.path, request.method
        self.requests.append((method, f"{host}{path}"))

        if host == "oauth2.googleapis.com" and path == "/token":
            return self._token(parse_qs(request.content.decode()))
        if host == "oauth2.googleapis.com" and path == "/revoke":
            self.revoked = True
            return httpx2.Response(200)
        if host == "openidconnect.googleapis.com":
            return httpx2.Response(200, json={"email": self.email})

        if request.headers.get("authorization") != f"Bearer {self.access_token}":
            return httpx2.Response(401, json={"error": {"message": "bad token"}})

        parts = [unquote(p) for p in path.removeprefix("/calendar/v3/").split("/")]
        if parts == ["users", "me", "calendarList"]:
            return httpx2.Response(200, json={"items": list(self.calendars.values())})
        if parts[:3] == ["users", "me", "calendarList"] and len(parts) == 4 and method == "PATCH":
            if COLOR not in self.granted:
                return httpx2.Response(403, json={"error": {"message": "Request had insufficient authentication scopes."}})
            if parts[3] not in self.calendars:
                return httpx2.Response(404, json={"error": {"message": "no calendar"}})
            if request.url.params.get("colorRgbFormat") != "true":
                return httpx2.Response(400, json={"error": {"message": "colorRgbFormat needed"}})
            self.calendars[parts[3]]["backgroundColor"] = json.loads(request.content)["backgroundColor"]
            return httpx2.Response(200, json=self.calendars[parts[3]])
        if parts[0] == "calendars" and len(parts) <= 2:
            return self._calendar(method, parts[1] if len(parts) == 2 else None, request)
        if parts[0] == "calendars" and parts[2] == "events":
            cal_id = parts[1]
            if cal_id not in self.calendars:
                return httpx2.Response(404, json={"error": {"message": "no calendar"}})
            if len(parts) == 3 and method == "GET":
                return self._list(cal_id, dict(request.url.params))
            if len(parts) == 3 and method == "POST":
                body = json.loads(request.content)
                return httpx2.Response(200, json=self.put_event(cal_id, **body))
            event_id = parts[3]
            if event_id not in self.events[cal_id]:
                return httpx2.Response(404, json={"error": {"message": "no event"}})
            if len(parts) == 5 and parts[4] == "move" and method == "POST":
                return self._move(cal_id, event_id, request.url.params["destination"])
            if method == "PATCH":
                return httpx2.Response(200, json=self.put_event(cal_id, id=event_id, **json.loads(request.content)))
            if method == "DELETE":
                self.cancel_event(cal_id, event_id)
                return httpx2.Response(204)
        return httpx2.Response(404, json={"error": {"message": f"unhandled {method} {path}"}})

    def _token(self, form) -> httpx2.Response:
        grant = form.get("grant_type", [""])[0]
        if self.client and (form.get("client_id", [""])[0], form.get("client_secret", [""])[0]) != self.client:
            return httpx2.Response(401, json={"error": "invalid_client", "error_description": "Unauthorized"})
        if grant == "authorization_code":
            self.redirects += form.get("redirect_uri", [])
            if form.get("code") != ["good-code"] or not form.get("code_verifier"):
                return httpx2.Response(400, json={"error": "invalid_grant"})
            return httpx2.Response(200, json={"access_token": self.access_token, "expires_in": 3600,
                                              "refresh_token": self.refresh_token, "scope": " ".join(self.granted)})
        if grant == "refresh_token":
            if self.revoked or form.get("refresh_token") != [self.refresh_token]:
                return httpx2.Response(400, json={"error": "invalid_grant"})
            return httpx2.Response(200, json={"access_token": self.access_token, "expires_in": 3600})
        return httpx2.Response(400, json={"error": "unsupported_grant_type"})

    def _calendar(self, method, cal_id, request) -> httpx2.Response:
        if MANAGE not in self.granted:
            return httpx2.Response(403, json={"error": {"message": "Request had insufficient authentication scopes."}})
        if cal_id is None and method == "POST":
            body = json.loads(request.content)
            new_id = f"c{next(self._ids)}@group.calendar.google.com"
            self.add_calendar(new_id, body["summary"], color="#d4537e")
            return httpx2.Response(200, json={"id": new_id, "summary": body["summary"], "timeZone": body.get("timeZone")})
        if cal_id not in self.calendars:
            return httpx2.Response(404, json={"error": {"message": "no calendar"}})
        if method == "PATCH":
            self.calendars[cal_id]["summary"] = json.loads(request.content)["summary"]
            return httpx2.Response(200, json={"id": cal_id, "summary": self.calendars[cal_id]["summary"]})
        if method == "DELETE":
            if self.calendars[cal_id]["primary"]:
                return httpx2.Response(400, json={"error": {"message": "Cannot delete primary calendar."}})
            del self.calendars[cal_id]
            del self.events[cal_id]
            return httpx2.Response(204)
        return httpx2.Response(404, json={"error": {"message": "unhandled"}})

    def _move(self, cal_id, event_id, destination) -> httpx2.Response:
        if destination not in self.calendars:
            return httpx2.Response(404, json={"error": {"message": "no calendar"}})
        event = dict(self.events[cal_id][event_id])
        self.cancel_event(cal_id, event_id)  # the old calendar reports it as cancelled
        event["status"] = "confirmed"
        self._touch(destination, event)
        self.events[destination][event_id] = event
        return httpx2.Response(200, json=event)

    def _list(self, cal_id, params) -> httpx2.Response:
        self.list_params.append(params)
        token = params.get("syncToken")
        if token:
            if self.expire_sync_tokens:
                self.expire_sync_tokens = False
                return httpx2.Response(410, json={"error": {"message": "sync token gone"}})
            since = int(token.removeprefix("tok-"))
            items = [e for e in self.events[cal_id].values() if self.change_seq[(cal_id, e["id"])] > since]
        else:
            # Like Google with singleEvents=false: cancelled times of repeating events still come.
            items = [e for e in self.events[cal_id].values()
                     if e["status"] != "cancelled" or (e.get("recurringEventId") and params.get("singleEvents") == "false")]
        return httpx2.Response(200, json={"items": items, "nextSyncToken": f"tok-{self.seq}"})
