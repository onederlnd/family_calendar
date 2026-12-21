"""A small client for the Google Calendar REST API (v3)."""

from collections.abc import Callable
from urllib.parse import quote

import httpx2

from app.google.errors import GoogleAuthError, GoogleError, SyncTokenExpired

API = "https://www.googleapis.com/calendar/v3"
MAX_PAGES = 40  # safety limit: 40 pages x 250 events


class GoogleCalendarApi:
    def __init__(self, http: httpx2.Client, access_token: Callable[[], str]):
        self.http = http
        self.access_token = access_token

    def _request(self, method: str, path: str, **kwargs) -> httpx2.Response:
        headers = {"Authorization": f"Bearer {self.access_token()}"}
        try:
            resp = self.http.request(method, API + path, headers=headers, timeout=30, **kwargs)
        except httpx2.HTTPError as e:
            raise GoogleError(f"Couldn't reach Google: {e}") from e
        if resp.status_code == 401:
            raise GoogleAuthError("Google rejected the sign-in.")
        return resp

    @staticmethod
    def _check(resp: httpx2.Response) -> dict:
        if resp.status_code >= 400:
            try:
                message = resp.json().get("error", {}).get("message", "")
            except ValueError:
                message = resp.text[:200]
            if resp.status_code == 403 and "insufficient" in message.lower():
                raise GoogleError("Google hasn't given this app permission for that. Reconnect the account and allow it.")
            raise GoogleError(f"Google Calendar error {resp.status_code}: {message}")
        return resp.json() if resp.content else {}

    def list_calendars(self) -> list[dict]:
        items, page_token = [], None
        for _ in range(MAX_PAGES):
            params = {"maxResults": 250}
            if page_token:
                params["pageToken"] = page_token
            body = self._check(self._request("GET", "/users/me/calendarList", params=params))
            items += body.get("items", [])
            page_token = body.get("nextPageToken")
            if not page_token:
                break
        return items

    def create_calendar(self, name: str, timezone: str) -> dict:
        return self._check(self._request("POST", "/calendars", json={"summary": name, "timeZone": timezone}))

    def rename_calendar(self, calendar_id: str, name: str) -> dict:
        return self._check(self._request("PATCH", f"/calendars/{quote(calendar_id, safe='')}", json={"summary": name}))

    def set_calendar_color(self, calendar_id: str, color: str) -> dict:
        """Color it in Google too, so it matches the person on the wall and in the Google app."""
        return self._check(self._request(
            "PATCH", f"/users/me/calendarList/{quote(calendar_id, safe='')}", params={"colorRgbFormat": "true"},
            json={"backgroundColor": color, "foregroundColor": "#ffffff"}))

    def delete_calendar(self, calendar_id: str) -> None:
        resp = self._request("DELETE", f"/calendars/{quote(calendar_id, safe='')}")
        if resp.status_code in (404, 410):  # already gone
            return
        self._check(resp)

    def list_events(self, calendar_id: str, sync_token: str | None) -> tuple[list[dict], str | None]:
        """All events (or, with a sync token, everything changed since). Returns (items, next_sync_token).

        singleEvents=false keeps a repeating event as one event with its rule; times changed or
        cancelled in Google come as events of their own, with recurringEventId.
        """
        items, page_token, next_token = [], None, None
        for _ in range(MAX_PAGES):
            params = {"singleEvents": "false", "maxResults": 250, "showDeleted": "true" if sync_token else "false"}
            if sync_token:
                params["syncToken"] = sync_token
            if page_token:
                params["pageToken"] = page_token
            resp = self._request("GET", f"/calendars/{quote(calendar_id, safe='')}/events", params=params)
            if resp.status_code == 410:
                raise SyncTokenExpired()
            body = self._check(resp)
            items += body.get("items", [])
            page_token = body.get("nextPageToken")
            next_token = body.get("nextSyncToken", next_token)
            if not page_token:
                break
        return items, next_token

    def insert_event(self, calendar_id: str, body: dict) -> dict:
        return self._check(self._request("POST", f"/calendars/{quote(calendar_id, safe='')}/events", json=body))

    def patch_event(self, calendar_id: str, event_id: str, body: dict) -> dict:
        path = f"/calendars/{quote(calendar_id, safe='')}/events/{quote(event_id, safe='')}"
        return self._check(self._request("PATCH", path, json=body))

    def move_event(self, calendar_id: str, event_id: str, destination: str) -> dict | None:
        """Move an event to another calendar (same account); it keeps its id. None if it's gone."""
        path = f"/calendars/{quote(calendar_id, safe='')}/events/{quote(event_id, safe='')}/move"
        resp = self._request("POST", path, params={"destination": destination})
        if resp.status_code in (404, 410):
            return None
        return self._check(resp)

    def delete_event(self, calendar_id: str, event_id: str) -> None:
        path = f"/calendars/{quote(calendar_id, safe='')}/events/{quote(event_id, safe='')}"
        resp = self._request("DELETE", path)
        if resp.status_code in (404, 410):  # already gone
            return
        self._check(resp)
