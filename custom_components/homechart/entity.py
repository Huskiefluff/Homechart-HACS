"""Shared parts of the Homechart entities."""
from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import HomechartHouseholdMember, HomechartTask
from .const import DOMAIN
from .coordinator import HomechartConfigEntry, HomechartCoordinator


class HomechartEntity[CoordinatorT: HomechartCoordinator](
    CoordinatorEntity[CoordinatorT]
):
    """An entity of the household, or of one member."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: CoordinatorT,
        entry: HomechartConfigEntry,
        member: HomechartHouseholdMember | None = None,
    ) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)
        self._entry = entry
        self._member = member
        owner = member.id if member else "household"
        # Unique IDs start with this. Changing it gives everybody new entities.
        self._unique_prefix = f"{entry.entry_id}_{owner}"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, self._unique_prefix)})

    def _assignee_names(self, task: HomechartTask) -> list[str]:
        """Return the names of the people a task is assigned to."""
        names = {m.id: m.name for m in self._entry.runtime_data.members}
        return [names.get(assignee, assignee) for assignee in task.assignees]
