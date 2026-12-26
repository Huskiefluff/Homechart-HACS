"""The Homechart actions."""
from __future__ import annotations

from collections.abc import Callable

import voluptuous as vol

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv

from .api import HomechartApiError
from .const import DOMAIN, SERVICE_ADD_EVENT, SERVICE_ADD_TASK, SERVICE_COMPLETE_TASK
from .coordinator import HomechartConfigEntry, HomechartCoordinator, HomechartData


def _optional[T](validator: Callable[..., T]) -> Callable[..., T | None]:
    """Accept an empty value, templates often give one."""

    def validate(value: object) -> T | None:
        return None if value is None or value == "" else validator(value)

    return validate


_STRINGS = _optional(vol.All(cv.ensure_list, [cv.string]))

ADD_TASK_SCHEMA = vol.Schema(
    {
        vol.Required("name"): cv.string,
        vol.Optional("due_date"): _optional(cv.date),
        vol.Optional("details"): _optional(cv.string),
        vol.Optional("project_id"): _optional(cv.string),
        vol.Optional("assignees"): _STRINGS,
        vol.Optional("tags"): _STRINGS,
    }
)

COMPLETE_TASK_SCHEMA = vol.Schema({vol.Required("task_id"): cv.string})

ADD_EVENT_SCHEMA = vol.Schema(
    {
        vol.Required("name"): cv.string,
        vol.Required("date_start"): cv.date,
        vol.Optional("date_end"): _optional(cv.date),
        vol.Optional("time_start"): _optional(cv.time),
        vol.Optional("duration"): _optional(cv.positive_int),
        vol.Optional("details"): _optional(cv.string),
        vol.Optional("location"): _optional(cv.string),
        vol.Optional("participants"): _STRINGS,
    }
)


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the actions."""

    def loaded_data() -> HomechartData:
        entry: HomechartConfigEntry
        for entry in hass.config_entries.async_entries(DOMAIN):
            if entry.state is ConfigEntryState.LOADED:
                return entry.runtime_data
        raise ServiceValidationError("Homechart is not connected")

    async def run(
        call: ServiceCall,
        function: Callable[..., object],
        coordinator: HomechartCoordinator,
    ) -> None:
        try:
            await hass.async_add_executor_job(lambda: function(**call.data))
        except HomechartApiError as err:
            raise HomeAssistantError(f"Homechart: {err}") from err
        await coordinator.async_refresh()

    async def add_task(call: ServiceCall) -> None:
        data = loaded_data()
        await run(call, data.api.create_task, data.tasks)

    async def complete_task(call: ServiceCall) -> None:
        data = loaded_data()
        await run(call, data.api.complete_task, data.tasks)

    async def add_event(call: ServiceCall) -> None:
        data = loaded_data()
        await run(call, data.api.create_event, data.events)

    for name, handler, schema in (
        (SERVICE_ADD_TASK, add_task, ADD_TASK_SCHEMA),
        (SERVICE_COMPLETE_TASK, complete_task, COMPLETE_TASK_SCHEMA),
        (SERVICE_ADD_EVENT, add_event, ADD_EVENT_SCHEMA),
    ):
        hass.services.async_register(DOMAIN, name, handler, schema=schema)
