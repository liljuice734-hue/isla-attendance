# Isla Attendance: first version

1 January 2027. On this PC only. Not on GitHub or the website.

## Checked

- 34 tests passed
- A visit in Edge as staff and supervisor: wrong PIN, clocking in, clocking out without internet, reopening the page without internet, sending later, correcting a forgotten time, removing a phone
- All supervisor pages fit a phone screen
- The PIN waiting on the phone could not be read there

## Found and fixed

- After midnight, a night guard who was still at work was missing from the day page
- A clock-in waiting on a phone was lost if the person had been taken off the list. It now goes to the supervisor

## Not checked

- A real phone. Edge was only set to a phone's size
- Real HTTPS, and many people clocking in at once
