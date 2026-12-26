"""Constants for the Homechart integration."""
from datetime import timedelta
from typing import Final

DOMAIN: Final = "homechart"
DEFAULT_NAME: Final = "Homechart"

# API
DEFAULT_URL: Final = "https://web.homechart.app"

# Config keys
CONF_API_KEY: Final = "api_key"
CONF_URL: Final = "url"

# Update intervals
SCAN_INTERVAL: Final = timedelta(minutes=1)
CALENDAR_SCAN_INTERVAL: Final = timedelta(minutes=1)

# Sensor types
SENSOR_TASKS_TODAY: Final = "tasks_today"
SENSOR_TASKS_OVERDUE: Final = "tasks_overdue"
SENSOR_TASKS_UPCOMING: Final = "tasks_upcoming"

# Attributes
ATTR_TASKS: Final = "tasks"
ATTR_COUNT: Final = "count"

# Services
SERVICE_ADD_TASK: Final = "add_task"
SERVICE_COMPLETE_TASK: Final = "complete_task"
SERVICE_ADD_EVENT: Final = "add_event"
