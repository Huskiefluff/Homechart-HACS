"""Data update coordinators for the Homechart integration."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import (
    HomechartApi,
    HomechartApiError,
    HomechartAuthError,
    HomechartEvent,
    HomechartHouseholdMember,
    HomechartProject,
    HomechartTask,
)
from .const import CALENDAR_SCAN_INTERVAL, SCAN_INTERVAL

_LOGGER = logging.getLogger(__name__)


@dataclass
class HomechartData:
    """What a loaded config entry uses."""

    api: HomechartApi
    members: list[HomechartHouseholdMember]
    tasks: HomechartTaskCoordinator
    events: HomechartEventCoordinator


type HomechartConfigEntry = ConfigEntry[HomechartData]


@dataclass
class HomechartTaskData:
    """Tasks and the projects they are in."""

    tasks: list[HomechartTask]
    projects: list[HomechartProject]


class HomechartCoordinator[DataT](DataUpdateCoordinator[DataT]):
    """Fetch one kind of data from Homechart."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: HomechartConfigEntry,
        name: str,
        interval: timedelta,
        fetch: Callable[[], DataT],
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass, _LOGGER, config_entry=entry, name=name, update_interval=interval
        )
        self._fetch = fetch

    async def _async_update_data(self) -> DataT:
        """Fetch data from Homechart."""
        try:
            return await self.hass.async_add_executor_job(self._fetch)
        except HomechartAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except HomechartApiError as err:
            raise UpdateFailed(str(err)) from err


class HomechartTaskCoordinator(HomechartCoordinator[HomechartTaskData]):
    """Fetch tasks and projects."""

    def __init__(
        self, hass: HomeAssistant, entry: HomechartConfigEntry, api: HomechartApi
    ) -> None:
        """Initialize the coordinator."""

        def fetch() -> HomechartTaskData:
            projects = api.get_projects()
            return HomechartTaskData(api.get_tasks(projects), projects)

        super().__init__(hass, entry, "Homechart Tasks", SCAN_INTERVAL, fetch)


class HomechartEventCoordinator(HomechartCoordinator[list[HomechartEvent]]):
    """Fetch calendar events."""

    def __init__(
        self, hass: HomeAssistant, entry: HomechartConfigEntry, api: HomechartApi
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass, entry, "Homechart Events", CALENDAR_SCAN_INTERVAL, api.get_events
        )
