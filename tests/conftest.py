"""A stand-in for the Homechart server."""
from __future__ import annotations

import copy
import re

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
import requests
import requests_mock

from custom_components.homechart.const import DOMAIN

URL = "https://web.homechart.app"
HOUSEHOLD = "00000000-0000-0000-0000-00000000000a"
ANN = "00000000-0000-0000-0000-000000000001"
BOB = "00000000-0000-0000-0000-000000000002"
PROJECT = "00000000-0000-0000-0000-0000000000b1"
TOKEN = "good-token"


def task(task_id: str, **changes) -> dict:
    """Return a task as Homechart sends it."""
    return {
        "assignees": [],
        "authAccountID": None,
        "authHouseholdID": HOUSEHOLD,
        "color": 3,
        "created": "2026-01-01T12:00:00Z",
        "details": "",
        "done": False,
        "dueDate": None,
        "duration": 15,
        "id": task_id,
        "lastDoneBy": None,
        "lastDoneDate": None,
        "name": task_id,
        "notify": True,
        "parentID": None,
        "planProjectID": None,
        "position": "a0",
        "recurOnDone": False,
        "recurrence": None,
        "tags": [],
        "template": False,
    } | changes


def event(event_id: str, **changes) -> dict:
    """Return an event as Homechart sends it."""
    return {
        "authHouseholdID": HOUSEHOLD,
        "dateStart": "2026-12-28",
        "details": "",
        "duration": 60,
        "id": event_id,
        "location": "",
        "name": event_id,
        "participants": [],
        "recurrence": None,
        "skipDays": [],
        "timeStart": "18:00",
        "timeZone": "America/New_York",
    } | changes


def rule(**changes) -> dict:
    """Return a repeat rule."""
    return {
        "count": 0,
        "day": 0,
        "end": None,
        "month": 0,
        "monthWeek": 0,
        "separation": 1,
        "weekday": 0,
        "weekdays": [],
    } | changes


class FakeHomechart:
    """Answers like Homechart does, and remembers what it was sent."""

    def __init__(self) -> None:
        """Fill the household."""
        self.format = "new"
        self.offline = False
        self.status: int | None = None
        self.token = TOKEN
        self.sent: list[tuple[str, str, dict]] = []
        self.data = {
            "auth/accounts": [
                {
                    "id": ANN,
                    "name": "Ann",
                    "primaryAuthHouseholdID": HOUSEHOLD,
                    "timeZone": "America/New_York",
                }
            ],
            "auth/households": [
                {
                    "id": HOUSEHOLD,
                    "members": [
                        {"authAccountID": ANN, "id": "m1", "name": "Ann"},
                        {"authAccountID": BOB, "id": "m2", "name": "Bob"},
                        {"authAccountID": None, "id": "m3", "name": "Not joined"},
                    ],
                }
            ],
            "plan/projects": [{"id": PROJECT, "name": "Garden"}],
            "plan/tasks": [],
            "calendar/events": [],
        }

    def find(self, path: str, item_id: str) -> dict | None:
        """Return one item."""
        return next((i for i in self.data[path] if i["id"].lower() == item_id.lower()), None)

    def answer(self, request, context) -> dict:
        """Answer a request."""
        if self.offline:
            raise requests.ConnectionError("offline")
        if self.status:
            context.status_code = self.status
            return {"error": {"code": self.status, "message": "Broken"}, "id": "x"}

        parts = request.path.removeprefix("/api/v1/").split("/")
        path, item_id = "/".join(parts[:2]), (parts[2] if len(parts) > 2 else None)
        found = self.find(path, item_id) if item_id else None
        signed_in = request.headers.get("Authorization") == f"Bearer {self.token}"

        if not signed_in or (item_id and not found):
            # Homechart answers this in both cases
            context.status_code = 404
            return {"error": {"code": 404, "message": "Item not found"}, "id": "x"}

        if request.method == "GET":
            return self.reply([found] if item_id else self.data[path])

        body = request.json() if request.body else {}
        self.sent.append((request.method, request.path, body))
        if request.method == "DELETE":
            self.data[path].remove(found)
            return self.reply([])
        if request.method == "PUT":
            # The whole item is replaced
            found.clear()
            found.update(body)
            return self.reply([found])
        make = task if path == "plan/tasks" else event
        made = make(f"new{len(self.data[path])}", **body)
        self.data[path].append(made)
        return self.reply([made])

    def reply(self, items: list[dict]) -> dict:
        """Wrap items in the reply format."""
        items = copy.deepcopy(items)
        if self.format == "new":
            return {
                "data": {
                    "hash": "h",
                    "ids": None,
                    "total": len(items),
                    "type": "t",
                    "value": items or None,
                    "warnings": None,
                },
                "id": "x",
            }
        if self.format == "old":
            return {"dataHash": "h", "dataType": "t", "dataValue": items, "status": 200}
        return {"result": items}


@pytest.fixture(autouse=True)
def _custom_integrations(enable_custom_integrations):
    """Load the integration from this repository."""


@pytest.fixture(autouse=True)
async def _time_zone(hass, freezer):
    """Use a time zone behind UTC, on a Friday evening: it is Saturday in UTC."""
    await hass.config.async_set_time_zone("America/New_York")
    freezer.move_to("2026-12-26T02:30:00+00:00")


@pytest.fixture
def server():
    """Replace Homechart."""
    fake = FakeHomechart()
    with requests_mock.Mocker() as mocker:
        mocker.register_uri(
            requests_mock.ANY, re.compile(f"{URL}/api/v1/.*"), json=fake.answer
        )
        yield fake


@pytest.fixture
def entry(hass) -> MockConfigEntry:
    """Return an entry as v1.0.0 made it."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Homechart",
        unique_id="homechart_-123456789",
        entry_id="ENTRY",
        data={"api_key": f"session:{TOKEN}", "url": URL, "name": "Homechart"},
    )
    entry.add_to_hass(hass)
    return entry


@pytest.fixture
def load(hass, entry):
    """Return a function that sets up the integration."""

    async def _load() -> MockConfigEntry:
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        return entry

    return _load
