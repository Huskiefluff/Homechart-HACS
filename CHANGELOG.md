# Changelog

## 1.1.1

### Changed

- Project lists show only their own name, like "Garden" instead of "Homechart Household Project: Garden", so you can tell them apart in the to-do menu. The household list is "All tasks".
- These lists are no longer on the "Homechart Household" device. Their entity IDs stay, so automations and dashboards keep working. If a voice assistant uses these lists, use the new names.

## 1.1.0

Requires Home Assistant 2026.10 or newer. Your entities, their names and their history stay.

### Fixed

- **Everything was empty since Homechart v2026.01.** Homechart changed the format of its replies. Both formats work now, and if it changes again you get an error instead of 0 tasks.
- **Ticking a task could lose its notes, date and people.** The whole task is sent back now. Repeating tasks move to their next date, like in Homechart.
- Changing the name, notes or due date in a to-do list was ignored.
- Adding tasks and events with a date failed. Events of more than one day work too.
- Monthly and yearly events were shown on wrong dates, "every 2 weeks" too, and old daily events disappeared after 365 times.
- Tasks due in the evening could be shown a day off.
- Starting without internet needed a manual reload. Home Assistant tries again by itself now.

### Changed

- When a session expires, Home Assistant asks you to sign in again.
- Actions that fail say why, instead of doing nothing.
- Events in another time zone are shown in your own time.
- Prepared for Home Assistant 2027.
- Removed the debug attributes `raw_assignees` and `debug_member_map`.
