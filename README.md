# Isla Attendance

Staff clock in and out on one shared phone at work. The supervisor sees who is there, the hours of each week, and what needs correcting.

This is a demo project by IslaTech. All people and times in the demo are invented.

## What it does

- Staff choose their name and enter a 4-number PIN
- Works without internet: the phone keeps the clock-in and sends it later, and it counts once
- Shows who is working, late, finished or not here, including night shifts
- Weekly hours, with a file for Excel
- A forgotten clock-out adds no hours until the supervisor enters the time and a reason
- Clock times are never changed or deleted. Corrections are stored beside them with a name and reason

## Try it

Needs Python 3.12.

```
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python run_demo.py
```

The window shows the supervisor's password and everyone's PIN. They are new at each start. Open the supervisor page, choose **Phones**, then **Use this phone**.

## Use it for real

```
.venv\Scripts\python -m app.add_supervisor "Name"
.venv\Scripts\python -m uvicorn --factory app.main:from_environment
```

| Setting | Meaning | If not set |
| --- | --- | --- |
| `ATTENDANCE_DB` | The database file | `attendance.db` |
| `ATTENDANCE_ZONE` | Time zone | `Africa/Lusaka` |
| `ATTENDANCE_HTTPS` | Set to `1` behind HTTPS | off |

Phones need HTTPS: without it, browsers block working offline and hiding the PIN. Copy the database file regularly, because the app makes no backups.

## Good to know

- With internet, the server's clock is used, so changing the phone's clock does nothing. Without internet, the phone's clock is used. If it is wrong when the phone connects again, the time is corrected and waits for the supervisor. Someone who changes the clock and then sets it back before connecting is not noticed.
- A PIN waiting on the phone is encrypted, and only the server can read it. After 5 wrong PINs, that person has to wait 5 minutes.
- Someone can still clock in for a friend who shares their PIN. There are no photos, fingerprints or locations.
- If the phone is lost or its browser data is cleared before it connects, waiting clock-ins are lost.
- It counts hours only. It does not work out pay, overtime, leave or public holidays.
- One server process and one workplace.

## Tests

```
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest
```
