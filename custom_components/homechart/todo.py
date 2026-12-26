"""Todo platform for Homechart integration."""
from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any

from homeassistant.components.todo import (
    TodoItem,
    TodoItemStatus,
    TodoListEntity,
    TodoListEntityFeature,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import slugify

from .api import (
    HomechartApiError,
    HomechartHouseholdMember,
    HomechartProject,
    HomechartTask,
)
from .coordinator import HomechartConfigEntry, HomechartTaskCoordinator
from .entity import HomechartEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HomechartConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up Homechart todo lists."""
    data = entry.runtime_data
    async_add_entities(
        [
            HomechartTodoList(data.tasks, entry),
            *(HomechartTodoList(data.tasks, entry, member=m) for m in data.members),
            *(
                HomechartTodoList(data.tasks, entry, project=project)
                for project in data.tasks.data.projects
            ),
        ]
    )


class HomechartTodoList(HomechartEntity[HomechartTaskCoordinator], TodoListEntity):
    """The tasks of the household, of one member or of one project."""

    _attr_supported_features = (
        TodoListEntityFeature.CREATE_TODO_ITEM
        | TodoListEntityFeature.UPDATE_TODO_ITEM
        | TodoListEntityFeature.DELETE_TODO_ITEM
        | TodoListEntityFeature.SET_DUE_DATE_ON_ITEM
        | TodoListEntityFeature.SET_DESCRIPTION_ON_ITEM
    )

    def __init__(
        self,
        coordinator: HomechartTaskCoordinator,
        entry: HomechartConfigEntry,
        *,
        member: HomechartHouseholdMember | None = None,
        project: HomechartProject | None = None,
    ) -> None:
        """Initialize the todo list."""
        super().__init__(coordinator, entry, member)
        self._api = entry.runtime_data.api
        self._project = project
        if project:
            self._attr_name = project.name
            self._attr_unique_id = f"{entry.entry_id}_project_{project.id}"
            object_id = f"project_{project.name}"
        else:
            self._attr_name = "Tasks" if member else "All tasks"
            self._attr_unique_id = f"{self._unique_prefix}_tasks"
            object_id = "all_tasks"
        if not member:
            # Home Assistant puts the name of the device in front, which leaves no
            # room for the name of the list. So these are not on a device.
            self._attr_device_info = None
            self.entity_id = f"todo.homechart_household_{slugify(object_id)}"

    @property
    def todo_items(self) -> list[TodoItem]:
        """Return the todo items."""
        show_completed = self._entry.options.get("show_completed_tasks", False)
        return [
            self._item(task)
            for task in self.coordinator.data.tasks
            if (show_completed or not task.done)
            and (not self._member or self._member.id in task.assignees)
            and (not self._project or self._project.id == task.project_id)
        ]

    def _item(self, task: HomechartTask) -> TodoItem:
        """Return a task as todo item."""
        return TodoItem(
            uid=task.id,
            summary=task.name,
            status=TodoItemStatus.COMPLETED
            if task.done
            else TodoItemStatus.NEEDS_ACTION,
            due=task.due_date,
            description="\n".join(
                filter(None, (self._assigned_to(task), task.details))
            ),
        )

    def _assigned_to(self, task: HomechartTask) -> str:
        """Return the line about assignees that is shown above the details."""
        if self._member or not task.assignees:
            return ""
        return f"Assigned to: {', '.join(self._assignee_names(task))}"

    async def async_create_todo_item(self, item: TodoItem) -> None:
        """Create a new todo item, for this member or in this project."""
        await self._run(
            self._api.create_task,
            item.summary,
            item.due,
            item.description,
            self._project.id if self._project else None,
            [self._member.id] if self._member else None,
        )

    async def async_update_todo_item(self, item: TodoItem) -> None:
        """Update what changed in a todo item."""
        task = next((t for t in self.coordinator.data.tasks if t.id == item.uid), None)
        if task is None:
            raise HomeAssistantError("This task is no longer in Homechart")

        shown = self._item(task)
        changes: dict[str, Any] = {}
        if item.summary and item.summary != shown.summary:
            changes["name"] = item.summary
        due = item.due.date() if isinstance(item.due, datetime) else item.due
        if due != shown.due:
            changes["due_date"] = due
        if (item.description or "") != shown.description:
            # The line about assignees is ours, it is not part of the details
            details = item.description or ""
            if assigned_to := self._assigned_to(task):
                details = details.removeprefix(assigned_to).removeprefix("\n")
            changes["details"] = details
        if item.status and item.status != shown.status:
            changes["done"] = item.status == TodoItemStatus.COMPLETED

        if changes:
            await self._run(lambda: self._api.update_task(task.id, **changes))

    async def async_delete_todo_items(self, uids: list[str]) -> None:
        """Delete todo items."""

        def delete() -> None:
            for uid in uids:
                self._api.delete_task(uid)

        await self._run(delete)

    async def _run(self, function: Callable[..., object], *args: Any) -> None:
        """Change something in Homechart, and fetch the result."""
        try:
            await self.hass.async_add_executor_job(function, *args)
        except HomechartApiError as err:
            raise HomeAssistantError(f"Homechart: {err}") from err
        finally:
            await self.coordinator.async_refresh()
