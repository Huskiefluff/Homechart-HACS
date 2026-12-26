"""Test the to-do lists and calendars."""
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr, entity_registry as er
import pytest

from .conftest import ANN, BOB, PROJECT, event, rule, task

ALL = "todo.homechart_household_all_tasks"
MINE = "todo.homechart_ann_tasks"
CHANGED_BY_TICKING = {"done", "lastDoneBy", "lastDoneDate"}


async def todo(hass, action: str, entity: str = ALL, **data) -> None:
    """Do something with a to-do list."""
    await hass.services.async_call(
        "todo", action, data, target={"entity_id": entity}, blocking=True
    )
    await hass.async_block_till_done(wait_background_tasks=True)


async def items(hass, entity: str) -> dict:
    """Return the open and completed items of a list, by name."""
    found = await hass.services.async_call(
        "todo",
        "get_items",
        {"status": ["needs_action", "completed"]},
        target={"entity_id": entity},
        blocking=True,
        return_response=True,
    )
    return {i["summary"]: i for i in found[entity]["items"]}


async def test_lists(hass, server, load) -> None:
    """Test what is in the lists."""
    server.data["plan/tasks"] = [
        task("Water", planProjectID=PROJECT, assignees=[ANN, BOB], details="Roses"),
        task("Loose"),
        task("Old", done=True),
    ]
    await load()
    assert set(await items(hass, ALL)) == {"Water", "Loose"}
    garden = await items(hass, "todo.homechart_household_project_garden")
    assert garden["Water"]["description"] == "Assigned to: Ann, Bob\nRoses"
    assert (await items(hass, MINE))["Water"]["description"] == "Roses"


async def test_tick_keeps_the_rest(hass, server, load) -> None:
    """Test that ticking a task does not lose anything. v1.0.0 sent only 3 fields."""
    before = task(
        "Water",
        details="Roses",
        dueDate="2026-12-24T23:30:00Z",
        assignees=[ANN, BOB],
        tags=["x"],
    )
    server.data["plan/tasks"] = [dict(before)]
    await load()
    await todo(hass, "update_item", item="Water", status="completed")

    after = server.find("plan/tasks", "Water")
    assert {k for k in after if after[k] != before[k]} == CHANGED_BY_TICKING
    assert after["done"] is True
    assert after["lastDoneBy"] == ANN
    assert after["lastDoneDate"] == "2026-12-25"
    assert set(after) == set(before)


async def test_edit_one_thing(hass, server, load) -> None:
    """Test changing name, notes and date, one at a time."""
    server.data["plan/tasks"] = [
        task("Water", details="Roses", dueDate="2026-12-24T23:30:00Z", assignees=[ANN])
    ]
    await load()
    stored = lambda: server.find("plan/tasks", "Water")  # noqa: E731

    await todo(hass, "update_item", item="Water", rename="Water it")
    assert (stored()["name"], stored()["details"]) == ("Water it", "Roses")

    # The list shows "Assigned to: Ann" above the notes, that must not be saved
    await todo(
        hass, "update_item", item="Water", description="Assigned to: Ann\nTulips"
    )
    assert stored()["details"] == "Tulips"

    # Another day at the same time, 18:30
    await todo(hass, "update_item", item="Water", due_date="2027-07-01")
    assert stored()["dueDate"] == "2027-07-01T22:30:00Z"

    await todo(hass, "update_item", item="Water", due_date=None, description=None)
    assert (stored()["dueDate"], stored()["details"]) == (None, "")
    assert stored()["done"] is False
    assert stored()["assignees"] == [ANN]


@pytest.mark.parametrize(
    ("changes", "due", "done"),
    [
        # Every week on Thursday 18:30. Daylight saving time does not matter.
        ({"recurrence": rule(weekdays=[4])}, "2026-12-31T23:30:00Z", False),
        # Weeks behind: the next date is after today
        (
            {"recurrence": rule(weekdays=[4]), "dueDate": "2026-10-01T22:30:00Z"},
            "2026-12-31T23:30:00Z",
            False,
        ),
        # Every 10 days, counted from when it is done
        (
            {"recurrence": rule(separation=10), "recurOnDone": True},
            "2027-01-04T23:30:00Z",
            False,
        ),
        ({"recurrence": rule(separation=10)}, "2027-01-03T23:30:00Z", False),
        # It was the last time
        (
            {"recurrence": rule(weekdays=[4], end="2026-12-30")},
            "2026-12-24T23:30:00Z",
            True,
        ),
        # A rule that does not repeat
        ({"recurrence": rule(separation=0)}, "2026-12-24T23:30:00Z", True),
    ],
)
async def test_tick_repeating_task(hass, server, load, changes, due, done) -> None:
    """Test that a repeating task moves on, as in Homechart's own app."""
    base = {
        "dueDate": "2026-12-24T23:30:00Z",
        "assignees": [ANN, BOB],
        "authAccountID": ANN,
        "details": "Roses",
    }
    server.data["plan/tasks"] = [task("Water", **(base | changes))]
    await load()
    await todo(hass, "update_item", MINE, item="Water", status="completed")
    after = server.find("plan/tasks", "Water")
    assert (after["dueDate"], after["done"]) == (due, done)
    assert after["details"] == "Roses"
    repeats = bool(after["recurrence"]["separation"])
    assert after["authAccountID"] == (BOB if repeats else ANN)


async def test_untick_add_and_remove(hass, server, load) -> None:
    """Test the other buttons of the to-do page."""
    server.data["plan/tasks"] = [task("Water", done=True)]
    entry = await load()
    hass.config_entries.async_update_entry(
        entry, options={"show_completed_tasks": True}
    )
    await todo(hass, "update_item", item="Water", status="needs_action")
    assert server.find("plan/tasks", "Water")["done"] is False

    await todo(hass, "add_item", MINE, item="Dust", due_date="2026-12-27")
    made = server.data["plan/tasks"][-1]
    assert (made["name"], made["assignees"]) == ("Dust", [ANN])
    assert made["dueDate"] == "2026-12-27T05:00:00Z"
    assert (await items(hass, MINE))["Dust"]["due"] == "2026-12-27"

    await todo(hass, "remove_item", item=["Water"])
    assert server.find("plan/tasks", "Water") is None

    server.offline = True
    with pytest.raises(HomeAssistantError, match="offline"):
        await todo(hass, "add_item", item="Lost")


async def agenda(hass, entity: str, start: str, end: str) -> list[tuple]:
    """Return what a calendar shows."""
    found = await hass.services.async_call(
        "calendar",
        "get_events",
        {"start_date_time": f"{start} 00:00:00", "end_date_time": f"{end} 00:00:00"},
        target={"entity_id": entity},
        blocking=True,
        return_response=True,
    )
    return [(e["summary"], e["start"], e["end"]) for e in found[entity]["events"]]


async def test_calendars(hass, server, load) -> None:
    """Test whose calendar shows what."""
    server.data["calendar/events"] = [
        event("Dinner"),
        event("Dentist", participants=[ANN], timeStart="09:00", duration=30),
        event("Trip", timeStart="00:00", duration=2 * 1440, participants=[ANN, BOB]),
        event("Birthday", timeStart=None, duration=None),
        # 18:00 in London is 13:00 in New York
        event("Call", timeZone="Europe/London", participants=[BOB]),
    ]
    server.data["plan/tasks"] = [
        task("Chore", dueDate="2026-12-29T01:00:00Z", assignees=[BOB])
    ]
    await load()
    week = ("2026-12-28", "2027-01-04")
    assert await agenda(hass, "calendar.homechart_household_calendar", *week) == [
        ("Birthday", "2026-12-28", "2026-12-29"),
        ("Dinner", "2026-12-28T18:00:00-05:00", "2026-12-28T19:00:00-05:00"),
    ]
    assert await agenda(hass, "calendar.homechart_ann_calendar", *week) == [
        ("Trip (Ann)", "2026-12-28", "2026-12-31"),
        ("Dentist (Ann)", "2026-12-28T09:00:00-05:00", "2026-12-28T09:30:00-05:00"),
    ]
    assert await agenda(hass, "calendar.homechart_bob_calendar", *week) == [
        ("Trip (Bob)", "2026-12-28", "2026-12-31"),
        ("📋 Chore (Bob)", "2026-12-28", "2026-12-29"),
        ("Call (Bob)", "2026-12-28T13:00:00-05:00", "2026-12-28T14:00:00-05:00"),
    ]
    # The last day of a trip is still shown
    late = await agenda(
        hass, "calendar.homechart_ann_calendar", "2026-12-30", "2026-12-31"
    )
    assert [e[0] for e in late] == ["Trip (Ann)"]


async def test_repeating_events(hass, server, load) -> None:
    """Test repeats, also far from today and years after they started."""
    server.data["calendar/events"] = [
        event("Pills", dateStart="2019-01-01", recurrence=rule(), skipDays=["2026-12-29"]),
        event("Rent", dateStart="2020-01-31", recurrence=rule(day=31)),
        event("Bins", dateStart="2026-12-01", recurrence=rule(separation=2, weekdays=[2])),
        event("Xmas", dateStart="2020-12-25", recurrence=rule(month=12, day=25)),
    ]
    await load()
    calendar = "calendar.homechart_household_calendar"

    async def dates(name: str, start: str, end: str) -> list[str]:
        return [e[1][:10] for e in await agenda(hass, calendar, start, end) if e[0] == name]

    assert await dates("Pills", "2026-12-28", "2026-12-31") == ["2026-12-28", "2026-12-30"]
    assert await dates("Rent", "2027-01-01", "2027-04-01") == [
        "2027-01-31",
        "2027-02-28",
        "2027-03-31",
    ]
    assert await dates("Bins", "2026-12-01", "2027-01-20") == [
        "2026-12-01",
        "2026-12-15",
        "2026-12-29",
        "2027-01-12",
    ]
    assert await dates("Xmas", "2028-01-01", "2030-01-01") == ["2028-12-25", "2029-12-25"]

    # It is 21:30 on December 25, today's events are over
    state = hass.states.get(calendar)
    assert (state.state, state.attributes["message"]) == ("off", "Pills")
    assert state.attributes["start_time"] == "2026-12-26 18:00:00"


async def test_list_names(hass, server, load) -> None:
    """Test that a list shows its own name only, also after an update of v1.1.0."""
    entry = await load()
    garden = "todo.homechart_household_project_garden"
    registry = er.async_get(hass)
    household = next(
        d
        for d in dr.async_entries_for_config_entry(dr.async_get(hass), "ENTRY")
        if d.name == "Homechart Household"
    )
    # As v1.1.0 left them
    registry.async_update_entity(
        garden, device_id=household.id, original_name="Project: Garden"
    )
    registry.async_update_entity(
        ALL, device_id=household.id, new_entity_id="todo.my_own_id"
    )
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    names = {s.entity_id: s.name for s in hass.states.async_all("todo")}
    assert names == {
        garden: "Garden",
        "todo.my_own_id": "All tasks",
        MINE: "Homechart: Ann Tasks",
        "todo.homechart_bob_tasks": "Homechart: Bob Tasks",
    }
    assert registry.async_get(garden).device_id is None
