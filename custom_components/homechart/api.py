"""Homechart API client."""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, tzinfo, UTC
from typing import Any
from zoneinfo import ZoneInfo

import requests

from .recurrence import next_due, repeats

_LOGGER = logging.getLogger(__name__)

DAY_MINUTES = 24 * 60


def _error_text(response: requests.Response) -> str:
    """Return the reason Homechart gives for an error."""
    try:
        error = response.json()["error"]
        return str(error.get("details") or error["message"])
    except (ValueError, KeyError, TypeError, AttributeError):
        return response.reason or "no reason given"


@dataclass
class HomechartTask:
    """Represents a Homechart task."""

    id: str
    name: str
    details: str | None = None
    done: bool = False
    due_date: date | None = None
    assignees: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    color: int | None = None
    project_id: str | None = None
    project_name: str | None = None
    last_done_date: date | None = None
    recurrence: dict | None = None


@dataclass
class HomechartEvent:
    """Represents a Homechart calendar event."""

    id: str
    name: str
    details: str | None = None
    location: str | None = None
    date_start: date | None = None
    date_end: date | None = None
    time_start: str | None = None
    duration: int | None = None
    participants: list[str] = field(default_factory=list)
    color: int | None = None
    all_day: bool = True
    recurrence: dict | None = None  # Recurrence info from API
    skip_days: list[date] = field(default_factory=list)  # Dates to skip for recurring
    time_zone: tzinfo | None = None  # The time zone time_start is in

    @property
    def days(self) -> int:
        """Return the number of days an all-day event takes."""
        if self.date_start and self.date_end and self.date_end > self.date_start:
            return (self.date_end - self.date_start).days + 1
        return (self.duration or 0) // DAY_MINUTES + 1


@dataclass
class HomechartProject:
    """Represents a Homechart project."""

    id: str
    name: str
    color: int | None = None


@dataclass
class HomechartHouseholdMember:
    """Represents a household member."""

    id: str
    name: str
    email: str | None = None


class HomechartApiError(Exception):
    """Homechart API error."""


class HomechartAuthError(HomechartApiError):
    """Homechart authentication error."""


class HomechartNotFoundError(HomechartApiError):
    """Homechart did not find the item, or does not know this session."""


class HomechartApi:
    """Homechart API client."""

    def __init__(
        self, url: str, api_key: str, time_zone: tzinfo | None = None
    ) -> None:
        """Initialize the API client.

        time_zone is used to turn Homechart's due times into local dates.

        api_key is "ID:TOKEN" or only the token of a Homechart session.
        """
        self._url = url.rstrip("/")
        self._time_zone = time_zone
        self._account: dict[str, Any] | None = None
        self._seen_warnings: set[str] = set()

        session_id, _, session_key = api_key.strip().rpartition(":")

        self._session = requests.Session()
        self._session.headers.update(
            {
                "Authorization": f"Bearer {session_key}",
                # Only self-hosted versions before v2026.01 use these
                "x-homechart-key": session_key,
            }
        )
        if session_id:
            self._session.headers["x-homechart-id"] = session_id

    def _request(
        self,
        method: str,
        endpoint: str,
        data: dict | None = None,
        params: dict | None = None,
    ) -> dict[str, Any]:
        """Make an API request."""
        url = f"{self._url}/api/v1{endpoint}"

        try:
            response = self._session.request(
                method=method,
                url=url,
                json=data,
                params=params,
                timeout=30,
            )
        except requests.RequestException as err:
            raise HomechartApiError(f"Request failed: {err}") from err

        if response.status_code == 401:
            raise HomechartAuthError("Invalid API key")

        if response.status_code == 403:
            raise HomechartAuthError("Access denied")

        if not response.ok:
            message = f"API error: {response.status_code} - {_error_text(response)}"
            if response.status_code == 404:
                raise HomechartNotFoundError(message)
            raise HomechartApiError(message)

        if response.status_code == 204 or not response.content:
            return {}

        try:
            reply = response.json()
        except ValueError as err:
            raise HomechartApiError(
                f"{endpoint} did not answer with JSON, is the URL right?"
            ) from err

        if not isinstance(reply, dict):
            raise HomechartApiError(f"Unexpected reply from {endpoint}")

        self._log_warnings(reply)
        return reply

    def _log_warnings(self, reply: dict[str, Any]) -> None:
        """Log what Homechart warns developers about, each warning once."""
        data = reply.get("data")
        for warning in (data.get("warnings") if isinstance(data, dict) else None) or []:
            if warning not in self._seen_warnings:
                self._seen_warnings.add(warning)
                _LOGGER.warning("Homechart says: %s", warning)

    @staticmethod
    def _items(endpoint: str, reply: dict[str, Any]) -> list[dict[str, Any]]:
        """Return the items in a reply.

        Homechart answers with {"data": {"value": [...]}} since v2026.01.
        Older, self-hosted versions answer with {"dataValue": [...]}.
        Anything else is an error: reading it as "no items" hides that
        Homechart changed something.
        """
        if isinstance(reply.get("data"), dict):
            items = reply["data"].get("value")
        elif "dataValue" in reply:
            items = reply["dataValue"]
        elif not reply.keys() - {"id"}:
            items = None  # An answer without any data
        else:
            raise HomechartApiError(
                f"Homechart changed its reply format for {endpoint}, "
                f"found: {', '.join(sorted(reply))}"
            )

        if items is None:
            return []
        if not isinstance(items, list):
            raise HomechartApiError(
                f"Homechart changed its reply format for {endpoint}, "
                f"found {type(items).__name__} instead of a list"
            )
        return items

    def _get_all(self, endpoint: str) -> list[dict[str, Any]]:
        """Return all items of one kind."""
        try:
            return self._items(endpoint, self._request("GET", endpoint))
        except HomechartNotFoundError:
            # An unknown session also gets "Item not found": this raises
            # HomechartAuthError when that is the reason
            self.get_account()
            raise

    def get_account(self) -> dict[str, Any]:
        """Return the account this session belongs to."""
        endpoint = "/auth/accounts"
        try:
            accounts = self._items(endpoint, self._request("GET", endpoint))
        except HomechartNotFoundError as err:
            raise HomechartAuthError(
                "Homechart does not know this session, it may have expired"
            ) from err
        self._account = accounts[0] if accounts else {}
        return self._account

    def _account_id(self) -> str | None:
        """Return the ID of the account this session belongs to."""
        account = self._account if self._account is not None else self.get_account()
        return account.get("id")

    def _owner(self) -> dict[str, Any]:
        """Return the owner of a new item: the household, if there is one."""
        account = self._account if self._account is not None else self.get_account()
        if household := account.get("primaryAuthHouseholdID"):
            return {"authHouseholdID": household}
        if account.get("id"):
            return {"authAccountID": account["id"]}
        return {}

    def _local(self, value: str) -> datetime | None:
        """Return a time from Homechart in the local time zone."""
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except (AttributeError, ValueError, TypeError):
            return None
        if parsed.tzinfo and self._time_zone:
            return parsed.astimezone(self._time_zone)
        return parsed

    def _due(self, value: date | str, at: datetime | None = None) -> str:
        """Return a due date the way Homechart wants it: a time in UTC.

        Midnight means that there is no time. Use the time of `at`, if given.
        """
        if isinstance(value, str):
            value = datetime.fromisoformat(value)
        if not isinstance(value, datetime):
            hour, minute = (at.hour, at.minute) if at else (0, 0)
            value = datetime(value.year, value.month, value.day, hour, minute)
        if value.tzinfo is None:
            value = (
                value.replace(tzinfo=self._time_zone)
                if self._time_zone
                else value.astimezone()
            )
        return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    def _today(self) -> date:
        """Return the local date."""
        return datetime.now(self._time_zone).date()

    def get_household_members(self) -> list[HomechartHouseholdMember]:
        """Get household members."""
        members = []

        # Events and tasks refer to members by their authAccountID, so that is
        # the ID to use. Members who have not joined yet do not have one.
        for household in self._get_all("/auth/households"):
            for member in household.get("members") or []:
                if not (account_id := member.get("authAccountID")):
                    continue
                if any(known.id == account_id for known in members):
                    continue
                members.append(
                    HomechartHouseholdMember(
                        id=account_id,
                        name=member.get("name") or "Unknown",
                        email=member.get("emailAddress"),
                    )
                )

        return members

    def get_projects(self) -> list[HomechartProject]:
        """Get all projects."""
        return [
            HomechartProject(
                id=item.get("id", ""),
                name=item.get("name", ""),
                color=item.get("color"),
            )
            for item in self._get_all("/plan/projects")
        ]

    def get_tasks(
        self, projects: list[HomechartProject] | None = None
    ) -> list[HomechartTask]:
        """Get all tasks."""
        if projects is None:
            projects = self.get_projects()
        project_names = {p.id: p.name for p in projects}

        tasks = []
        for item in self._get_all("/plan/tasks"):
            if item.get("template"):
                continue  # A pattern for new tasks, nothing to do

            due = self._local(item["dueDate"]) if item.get("dueDate") else None
            last_done = (
                self._local(item["lastDoneDate"]) if item.get("lastDoneDate") else None
            )
            project_id = item.get("planProjectID")

            tasks.append(
                HomechartTask(
                    id=item.get("id", ""),
                    name=item.get("name", ""),
                    details=item.get("details"),
                    done=item.get("done") or False,
                    due_date=due.date() if due else None,
                    assignees=item.get("assignees") or item.get("participants") or [],
                    tags=item.get("tags") or [],
                    color=item.get("color"),
                    project_id=project_id,
                    project_name=project_names.get(project_id),
                    last_done_date=last_done.date() if last_done else None,
                    recurrence=item.get("recurrence"),
                )
            )

        return tasks

    def create_task(
        self,
        name: str,
        due_date: date | str | None = None,
        details: str | None = None,
        project_id: str | None = None,
        assignees: list[str] | None = None,
        tags: list[str] | None = None,
    ) -> HomechartTask:
        """Create a new task."""
        payload: dict[str, Any] = {"name": name, **self._owner()}

        if due_date:
            try:
                payload["dueDate"] = self._due(due_date)
            except ValueError as err:
                raise HomechartApiError(f"Not a date: {due_date}") from err
        if details:
            payload["details"] = details
        if project_id:
            payload["planProjectID"] = project_id
        if assignees:
            payload["assignees"] = assignees
        if tags:
            payload["tags"] = tags

        created = self._items(
            "/plan/tasks", self._request("POST", "/plan/tasks", data=payload)
        )
        task_data = created[0] if created else {}
        return HomechartTask(
            id=task_data.get("id", ""),
            name=task_data.get("name", name),
            details=details,
            due_date=due_date,
            assignees=assignees or [],
            tags=tags or [],
            project_id=project_id,
        )

    def complete_task(self, task_id: str) -> None:
        """Mark a task as complete, or move a repeating task to its next date."""
        self.update_task(task_id, done=True)

    def uncomplete_task(self, task_id: str) -> None:
        """Mark a task as incomplete."""
        self.update_task(task_id, done=False)

    def update_task(
        self, task_id: str, *, done: bool | None = None, **changes: Any
    ) -> None:
        """Change a task: done, name, details and due_date.

        Homechart replaces the whole task, so everything that does not change
        has to be sent back as it was. Otherwise it would be lost.
        """
        endpoint = f"/plan/tasks/{task_id}"
        items = self._items(endpoint, self._request("GET", endpoint))
        if not items or items[0].get("id") != task_id:
            raise HomechartApiError(f"Task not found: {task_id}")

        task = dict(items[0])
        task.pop("children", None)

        if "name" in changes:
            task["name"] = changes["name"]
        if "details" in changes:
            task["details"] = changes["details"] or ""
        if "due_date" in changes:
            due = changes["due_date"]
            old = self._local(task["dueDate"]) if task.get("dueDate") else None
            task["dueDate"] = self._due(due, old) if due else None

        if done:
            self._finish(task)
        elif done is False:
            task["done"] = False

        self._request("PUT", endpoint, data=task)

    def _finish(self, task: dict[str, Any]) -> None:
        """Complete a task the way Homechart's own app does."""
        today = self._today()
        account_id = self._account_id()
        rule = task.get("recurrence")
        due = self._local(task["dueDate"]) if task.get("dueDate") else None

        if repeats(rule) and due is None:
            raise HomechartApiError(
                f"{task.get('name')} repeats but has no due date, "
                "complete it in Homechart"
            )

        if account_id:
            task["lastDoneBy"] = account_id
        task["lastDoneDate"] = today.isoformat()

        if not repeats(rule):
            task["done"] = True
            return

        # The next assignee gets the next turn
        if assignees := task.get("assignees"):
            turn = task.get("authAccountID")
            index = assignees.index(turn) + 1 if turn in assignees else 0
            task["authAccountID"] = assignees[index % len(assignees)]

        created = self._local(task["created"]) if task.get("created") else None
        current = due.date()
        if task.get("recurOnDone") and current < today:
            current = today
        next_date = next_due(
            current,
            created.date() if created else current,
            today + timedelta(days=1),
            rule,
        )

        task["done"] = next_date is None
        if next_date:
            task["dueDate"] = self._due(next_date, due)

    def delete_task(self, task_id: str) -> None:
        """Delete a task."""
        self._request("DELETE", f"/plan/tasks/{task_id}")

    def get_events(self) -> list[HomechartEvent]:
        """Get all calendar events."""
        events = []

        for item in self._get_all("/calendar/events"):
            if not (start := _date(item.get("dateStart"))):
                continue

            duration = item.get("duration")
            time_start = item.get("timeStart")
            whole_days = duration is None or duration % DAY_MINUTES == 0

            events.append(
                HomechartEvent(
                    id=item.get("id", ""),
                    name=item.get("name", ""),
                    details=item.get("details"),
                    location=item.get("location"),
                    date_start=start,
                    date_end=_date(item.get("dateEnd")),
                    time_start=time_start,
                    duration=duration,
                    participants=item.get("participants")
                    or item.get("assignees")
                    or item.get("authHouseholdMembers")
                    or [],
                    color=item.get("color"),
                    all_day=not time_start
                    or not duration
                    or (whole_days and time_start[:5] == "00:00"),
                    recurrence=item.get("recurrence"),
                    skip_days=[d for s in item.get("skipDays") or [] if (d := _date(s))],
                    time_zone=self._event_time_zone(item.get("timeZone")),
                )
            )

        return events

    def _event_time_zone(self, name: str | None) -> tzinfo | None:
        """Return the time zone of an event."""
        try:
            return ZoneInfo(name) if name else self._time_zone
        except (ValueError, OSError, KeyError):
            return self._time_zone

    def create_event(
        self,
        name: str,
        date_start: date | str,
        date_end: date | str | None = None,
        time_start: time | str | None = None,
        duration: int | None = None,
        details: str | None = None,
        location: str | None = None,
        participants: list[str] | None = None,
    ) -> None:
        """Create a calendar event."""
        start = _date(date_start)
        end = _date(date_end) if date_end else start
        if not start or not end:
            raise HomechartApiError(f"Not a date: {date_end if start else date_start}")
        if end < start:
            raise HomechartApiError("The event ends before it starts")

        # Homechart has no end date. All-day events start at 00:00, and take 0
        # minutes, or a full day more for each following day.
        more_days = (end - start).days * DAY_MINUTES
        if time_start:
            at = str(time_start)[:5]  # HH:MM, without seconds
            minutes = more_days + int(duration or 60)
        else:
            at = "00:00"
            minutes = more_days

        payload: dict[str, Any] = {
            "name": name,
            **self._owner(),
            "dateStart": start.isoformat(),
            "timeStart": at,
            "duration": minutes,
        }
        if self._time_zone:
            payload["timeZone"] = str(self._time_zone)
        if details:
            payload["details"] = details
        if location:
            payload["location"] = location
        if participants:
            payload["participants"] = participants

        self._request("POST", "/calendar/events", data=payload)


def _date(value: date | str | None) -> date | None:
    """Return a date from Homechart or Home Assistant."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None
