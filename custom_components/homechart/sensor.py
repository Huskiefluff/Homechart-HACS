"""Sensor platform for Homechart integration."""
from __future__ import annotations

from datetime import timedelta
from typing import Any

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .api import HomechartHouseholdMember, HomechartTask
from .const import (
    ATTR_COUNT,
    ATTR_TASKS,
    SENSOR_TASKS_OVERDUE,
    SENSOR_TASKS_TODAY,
    SENSOR_TASKS_UPCOMING,
)
from .coordinator import HomechartConfigEntry, HomechartTaskCoordinator
from .entity import HomechartEntity

SENSORS = {
    SENSOR_TASKS_TODAY: ("Tasks Due Today", "mdi:calendar-today"),
    SENSOR_TASKS_OVERDUE: ("Overdue Tasks", "mdi:calendar-alert"),
    SENSOR_TASKS_UPCOMING: ("Upcoming Tasks", "mdi:calendar-week"),
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HomechartConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up Homechart sensors."""
    data = entry.runtime_data
    async_add_entities(
        HomechartTaskSensor(data.tasks, entry, sensor_type, member)
        for member in (None, *data.members)
        for sensor_type in SENSORS
    )


class HomechartTaskSensor(HomechartEntity[HomechartTaskCoordinator], SensorEntity):
    """The number of open tasks of the household, or of one member."""

    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = "tasks"

    def __init__(
        self,
        coordinator: HomechartTaskCoordinator,
        entry: HomechartConfigEntry,
        sensor_type: str,
        member: HomechartHouseholdMember | None,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, entry, member)
        self._sensor_type = sensor_type
        self._attr_name, self._attr_icon = SENSORS[sensor_type]
        self._attr_unique_id = f"{self._unique_prefix}_{sensor_type}"

    @property
    def native_value(self) -> int:
        """Return the number of tasks."""
        return len(self._tasks())

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the tasks."""
        tasks = self._tasks()
        attributes: dict[str, Any] = {
            ATTR_COUNT: len(tasks),
            ATTR_TASKS: [self._describe(task) for task in tasks[:10]],
        }
        if self._member:
            attributes["member"] = self._member.name
        return attributes

    def _describe(self, task: HomechartTask) -> dict[str, Any]:
        """Return a task as attributes."""
        description: dict[str, Any] = {
            "id": task.id,
            "name": task.name,
            "due_date": task.due_date.isoformat() if task.due_date else None,
            "done": task.done,
        }
        if task.details:
            description["details"] = task.details
        if task.project_name:
            description["project"] = task.project_name
        if task.assignees and not self._member:
            description["assignees"] = self._assignee_names(task)
        if task.tags:
            description["tags"] = task.tags
        return description

    def _tasks(self) -> list[HomechartTask]:
        """Return the open tasks this sensor counts."""
        today = dt_util.now().date()
        last = today + timedelta(days=self._entry.options.get("upcoming_days", 7))
        return [
            task
            for task in self.coordinator.data.tasks
            if task.due_date
            and not task.done
            and (not self._member or self._member.id in task.assignees)
            and (
                (self._sensor_type == SENSOR_TASKS_TODAY and task.due_date == today)
                or (self._sensor_type == SENSOR_TASKS_OVERDUE and task.due_date < today)
                or (
                    self._sensor_type == SENSOR_TASKS_UPCOMING
                    and today <= task.due_date <= last
                )
            )
        ]
