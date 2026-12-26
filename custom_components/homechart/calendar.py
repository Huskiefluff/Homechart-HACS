"""Calendar platform for Homechart integration."""
from __future__ import annotations

from collections.abc import Iterator
from datetime import date, datetime, time, timedelta

from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .api import HomechartEvent, HomechartHouseholdMember
from .coordinator import (
    HomechartConfigEntry,
    HomechartEventCoordinator,
    HomechartTaskCoordinator,
)
from .entity import HomechartEntity
from .recurrence import occurrences, repeats

DAY = timedelta(days=1)

# How far ahead to look for the next event, which is the state of the calendar.
# The calendar page asks for the dates it shows and has no limit.
NEXT_EVENT_DAYS = 400


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HomechartConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up Homechart calendars."""
    data = entry.runtime_data
    async_add_entities(
        HomechartCalendar(data.events, data.tasks, entry, member)
        for member in (None, *data.members)
    )


class HomechartCalendar(HomechartEntity[HomechartEventCoordinator], CalendarEntity):
    """The events and tasks of one member, or those nobody is assigned to."""

    _attr_name = "Calendar"

    def __init__(
        self,
        coordinator: HomechartEventCoordinator,
        task_coordinator: HomechartTaskCoordinator,
        entry: HomechartConfigEntry,
        member: HomechartHouseholdMember | None,
    ) -> None:
        """Initialize the calendar."""
        super().__init__(coordinator, entry, member)
        self._task_coordinator = task_coordinator
        self._attr_unique_id = f"{self._unique_prefix}_calendar"

    async def async_added_to_hass(self) -> None:
        """Also update when the tasks change."""
        await super().async_added_to_hass()
        self.async_on_remove(
            self._task_coordinator.async_add_listener(self._handle_task_update)
        )

    @callback
    def _handle_task_update(self) -> None:
        """Handle new tasks."""
        self.async_write_ha_state()

    @property
    def event(self) -> CalendarEvent | None:
        """Return the current or next event."""
        now = dt_util.now()
        return min(
            self._between(now, now + timedelta(days=NEXT_EVENT_DAYS), first_only=True),
            key=lambda event: event.start_datetime_local,
            default=None,
        )

    async def async_get_events(
        self, hass: HomeAssistant, start_date: datetime, end_date: datetime
    ) -> list[CalendarEvent]:
        """Return the events between two times."""
        return sorted(
            self._between(start_date, end_date),
            key=lambda event: event.start_datetime_local,
        )

    def _is_mine(self, people: list[str]) -> bool:
        """Return if an event or task for these people belongs in this calendar."""
        return self._member.id in people if self._member else not people

    def _between(
        self, start: datetime, end: datetime, first_only: bool = False
    ) -> Iterator[CalendarEvent]:
        """Yield the events and tasks that take place between two times.

        first_only yields only the first date of each repeating event.
        """
        suffix = f" ({self._member.name})" if self._member else ""

        for event in self.coordinator.data:
            if not self._is_mine(event.participants):
                continue
            for found in self._dates(event, start.date(), end.date(), suffix):
                if found.end_datetime_local > start and found.start_datetime_local < end:
                    yield found
                    if first_only:
                        break

        for task in self._task_coordinator.data.tasks:
            if task.done or not task.due_date or not self._is_mine(task.assignees):
                continue
            found = CalendarEvent(
                summary=f"📋 {task.name}{suffix}",
                start=task.due_date,
                end=task.due_date + DAY,
                description=task.details,
                uid=f"task_{task.id}",
            )
            if found.end_datetime_local > start and found.start_datetime_local < end:
                yield found

    @staticmethod
    def _dates(
        event: HomechartEvent, first: date, last: date, suffix: str
    ) -> Iterator[CalendarEvent]:
        """Yield the event on each date it takes place."""
        assert event.date_start
        at = None if event.all_day else dt_util.parse_time(event.time_start or "")
        length = (
            timedelta(minutes=event.duration or 0) if at else event.days * DAY
        )

        # A day extra on both sides, for long events and other time zones
        for day in occurrences(
            event.date_start,
            event.recurrence,
            first - length - DAY,
            last + DAY,
            set(event.skip_days),
        ):
            start: date | datetime = day
            end: date | datetime = day + length
            if at:
                time_zone = event.time_zone or dt_util.get_default_time_zone()
                moment = dt_util.as_utc(
                    datetime.combine(day, time(at.hour, at.minute), time_zone)
                )
                start = dt_util.as_local(moment)
                end = dt_util.as_local(moment + length)
            uid = f"event_{event.id}"
            yield CalendarEvent(
                summary=f"{event.name}{suffix}",
                start=start,
                end=end,
                description=event.details,
                location=event.location,
                uid=f"{uid}_{day.isoformat()}" if repeats(event.recurrence) else uid,
            )
