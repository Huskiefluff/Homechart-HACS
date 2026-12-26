"""Test setup, sign-in, sensors and actions."""
from datetime import timedelta

from homeassistant.config_entries import ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr, entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed
import voluptuous as vol

from custom_components.homechart.const import DOMAIN

from .conftest import ANN, BOB, HOUSEHOLD, PROJECT, TOKEN, URL, task

OVERDUE = "sensor.homechart_household_overdue_tasks"


def fill(server) -> None:
    """Add tasks: Ann has 1 overdue, 1 today at 21:45 (2:45 the next day in UTC)."""
    server.data["plan/tasks"] = [
        task("late", dueDate="2026-12-20T15:00:00Z", assignees=[ANN]),
        task("tonight", dueDate="2026-12-26T02:45:00Z", assignees=[ANN]),
        task("later", dueDate="2026-12-30T15:00:00Z", planProjectID=PROJECT),
        task("done", dueDate="2026-12-20T15:00:00Z", done=True),
        task("pattern", dueDate="2026-12-20T15:00:00Z", template=True),
        task("someday"),
    ]


@pytest.mark.parametrize("reply_format", ["new", "old"])
async def test_sensors(hass, server, load, reply_format) -> None:
    """Test the numbers, with the reply formats of before and after v2026.01."""
    server.format = reply_format
    fill(server)
    entry = await load()
    assert entry.state is ConfigEntryState.LOADED

    states = {
        "homechart_household_overdue_tasks": "1",
        "homechart_household_tasks_due_today": "1",
        "homechart_household_upcoming_tasks": "2",
        "homechart_ann_overdue_tasks": "1",
        "homechart_ann_tasks_due_today": "1",
        "homechart_bob_overdue_tasks": "0",
    }
    for name, value in states.items():
        assert hass.states.get(f"sensor.{name}").state == value, name

    attributes = hass.states.get(OVERDUE).attributes
    assert attributes["tasks"][0]["assignees"] == ["Ann"]
    assert "debug_member_map" not in attributes
    assert "raw_assignees" not in attributes["tasks"][0]


async def test_old_entities_come_back(hass, server, load, caplog) -> None:
    """Test that the unique IDs are those of v1.0.0, so names and history stay."""
    await load()
    found = {e.unique_id for e in er.async_get(hass).entities.values()}
    expected = {f"ENTRY_project_{PROJECT}"}
    for owner in ("household", ANN, BOB):
        expected |= {
            f"ENTRY_{owner}_{kind}"
            for kind in (
                "tasks_today",
                "tasks_overdue",
                "tasks_upcoming",
                "calendar",
                "tasks",
            )
        }
    assert found == expected

    devices = {
        d.name: d for d in dr.async_entries_for_config_entry(dr.async_get(hass), "ENTRY")
    }
    assert set(devices) == {"Homechart Household", "Homechart: Ann", "Homechart: Bob"}
    household = devices["Homechart Household"]
    assert household.identifiers == {(DOMAIN, "ENTRY_household")}
    assert devices["Homechart: Ann"].identifiers == {(DOMAIN, f"ENTRY_{ANN}")}
    assert devices["Homechart: Ann"].via_device_id == household.id
    assert "deprecated" not in caplog.text.lower()
    assert "Detected" not in caplog.text


async def test_unknown_format_is_an_error(hass, server, load) -> None:
    """Test that a changed reply format does not look like 'no tasks'."""
    fill(server)
    entry = await load()
    server.format = "changed"
    async_fire_time_changed(hass, fire_all=True)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(OVERDUE).state == "unavailable"
    await hass.config_entries.async_reload(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert "changed its reply format" in entry.reason


@pytest.mark.parametrize("problem", ["offline", "broken"])
async def test_retries_when_not_reachable(hass, server, load, freezer, problem) -> None:
    """Test starting without internet: Home Assistant tries again by itself."""
    server.offline = problem == "offline"
    server.status = 500 if problem == "broken" else None
    entry = await load()
    assert entry.state is ConfigEntryState.SETUP_RETRY

    server.offline, server.status = False, None
    freezer.tick(timedelta(minutes=2))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.state is ConfigEntryState.LOADED


async def test_expired_session_asks_to_sign_in(hass, server, load) -> None:
    """Test a session that no longer works, and signing in again."""
    server.token = "new-token"
    entry = await load()
    assert entry.state is ConfigEntryState.SETUP_ERROR
    (flow,) = hass.config_entries.flow.async_progress()
    assert flow["context"]["source"] == "reauth"

    configure = hass.config_entries.flow.async_configure
    result = await configure(flow["flow_id"], {"api_key": "id:wrong"})
    assert result["errors"] == {"base": "invalid_auth"}
    result = await configure(flow["flow_id"], {"api_key": "id:new-token"})
    assert result["reason"] == "reauth_successful"
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    assert entry.data["url"] == URL


async def test_session_expires_while_running(hass, server, load) -> None:
    """Test that the sign-in request also comes when it is running."""
    await load()
    server.token = "new-token"
    async_fire_time_changed(hass, fire_all=True)
    await hass.async_block_till_done(wait_background_tasks=True)
    flows = hass.config_entries.flow.async_progress()
    assert [f["context"]["source"] for f in flows] == ["reauth"]
    assert hass.states.get(OVERDUE).state == "unavailable"


async def test_add_once(hass, server, load) -> None:
    """Test adding, and that the same account cannot be added twice."""

    async def add(key: str):
        flow = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": "user"}
        )
        return await hass.config_entries.flow.async_configure(
            flow["flow_id"], {"api_key": key, "url": URL, "name": "Homechart"}
        )

    server.offline = True
    assert (await add(f"id:{TOKEN}"))["errors"] == {"base": "cannot_connect"}
    server.offline = False
    assert (await add("id:wrong"))["errors"] == {"base": "invalid_auth"}

    entry = await load()
    assert entry.unique_id == ANN
    assert (await add(f"id:{TOKEN}"))["reason"] == "already_configured"

    await hass.config_entries.async_remove(entry.entry_id)
    result = await add(f"id:{TOKEN}")
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()


async def test_reconfigure_and_options(hass, server, load) -> None:
    """Test changing the token and the options."""
    fill(server)
    entry = await load()
    flow = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"api_key": f"other:{TOKEN}", "url": URL}
    )
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    assert entry.data["api_key"] == f"other:{TOKEN}"

    flow = await hass.config_entries.options.async_init(entry.entry_id)
    await hass.config_entries.options.async_configure(
        flow["flow_id"], {"show_completed_tasks": True, "upcoming_days": 1}
    )
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    assert hass.states.get("sensor.homechart_household_upcoming_tasks").state == "1"
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_add_task_action(hass, server, load) -> None:
    """Test adding a task."""
    await load()
    await hass.services.async_call(
        DOMAIN,
        "add_task",
        {"name": "Trash", "due_date": "2026-12-25", "assignees": [BOB], "details": ""},
        blocking=True,
    )
    assert server.sent == [
        (
            "POST",
            "/api/v1/plan/tasks",
            {
                "name": "Trash",
                "authHouseholdID": HOUSEHOLD,
                "dueDate": "2026-12-25T05:00:00Z",
                "assignees": [BOB],
            },
        )
    ]
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get("sensor.homechart_bob_tasks_due_today").state == "1"


@pytest.mark.parametrize(
    ("given", "sent"),
    [
        # What script.add_homechart_event sends
        (
            {"participants": [ANN, BOB]},
            {"participants": [ANN, BOB], "timeStart": "00:00", "duration": 0},
        ),
        ({"date_end": "2027-01-04"}, {"timeStart": "00:00", "duration": 2880}),
        # The time selector gives seconds
        ({"time_start": "14:30:00"}, {"timeStart": "14:30", "duration": 60}),
        ({"time_start": "14:30", "duration": 90}, {"timeStart": "14:30", "duration": 90}),
        ({"time_start": "", "location": ""}, {"timeStart": "00:00", "duration": 0}),
    ],
)
async def test_add_event_action(hass, server, load, given, sent) -> None:
    """Test adding an event."""
    await load()
    data = {"name": "Dentist", "date_start": "2027-01-02"} | given
    await hass.services.async_call(DOMAIN, "add_event", data, blocking=True)
    assert server.sent[0][2] == {
        "name": "Dentist",
        "authHouseholdID": HOUSEHOLD,
        "dateStart": "2027-01-02",
        "timeZone": "America/New_York",
    } | sent


async def test_action_errors_are_shown(hass, server, load) -> None:
    """Test that an action that fails says so."""
    entry = await load()

    async def call(service: str, data: dict) -> None:
        await hass.services.async_call(DOMAIN, service, data, blocking=True)

    with pytest.raises(HomeAssistantError, match="Item not found"):
        await call("complete_task", {"task_id": "gone"})
    with pytest.raises(HomeAssistantError, match="ends before"):
        await call(
            "add_event",
            {"name": "x", "date_start": "2027-01-02", "date_end": "2027-01-01"},
        )
    with pytest.raises(vol.Invalid):
        await call("add_event", {"name": "x", "date_start": "tomorrow"})
    server.offline = True
    with pytest.raises(HomeAssistantError, match="offline"):
        await call("add_task", {"name": "x"})
    server.offline = False
    await hass.config_entries.async_unload(entry.entry_id)
    with pytest.raises(ServiceValidationError, match="not connected"):
        await call("add_task", {"name": "x"})
    assert server.sent == []
