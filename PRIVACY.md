# Privacy Policy — Family Calendar

_Last updated: December 11, 2026_

Family Calendar is a self-hosted app that a family runs on its own device (for example a
Raspberry Pi with a touchscreen) to show a shared calendar. This policy explains what the
app does with Google account data.

## Who runs it

There is no Family Calendar service or company. Each copy of the app is installed and run
by a household on hardware it controls. The developer of this project does not operate any
server for it and never receives any of your data.

## What Google data the app accesses

When a family member chooses to connect their Google account, the app asks Google for
permission to:

- **See your email address**: to show which account is connected.
- **See your list of calendars** (`calendar.readonly`): so you can choose which calendars
  appear on the family screen.
- **View and edit events** (`calendar.events`): to show events on the family screen, and to
  save events created or changed on the screen back to your Google Calendar.
- **Make calendars for the family** (`calendar.calendars`): to create a calendar for a family
  member, and rename or delete the ones the app made.
- **Set calendar colors** (`calendar.calendarlist`): to color a family member's calendar with
  their color, so it matches on the screen and in Google Calendar.

## How the data is used

Google data is used only to show and sync your family's calendars within the app:

- Events from the calendars you choose are displayed on your family's screen and on
  devices in your home that open the app.
- Events you add, edit or delete in the app are sent to your Google Calendar.

The app does not use Google data for advertising, profiling, analytics or any other
purpose, and does not use it to train AI or machine-learning models.

## Where the data is stored

- Everything stays on the device running the app, in a local database, and on any phones a
  parent connects to it. Phones copy events directly over the home Wi-Fi, never through a server.
- Google sign-in tokens are stored encrypted, with a key kept only on that device.
- Only events from about 90 days ago to about a year ahead are kept.
- The app has no analytics, tracking or third-party services. Its only network
  connections are to Google, to sync calendars.

## Sharing

Google data is **never sold, shared with, or transferred to anyone**. It does not leave
the device running the app except to communicate with Google itself, and to sync events to the
phones a parent connects.

Family Calendar's use and transfer of information received from Google APIs adheres to the
[Google API Services User Data Policy](https://developers.google.com/terms/api-services-user-data-policy),
including the Limited Use requirements.

## Removing your data

- **In the app:** a parent can disconnect a Google account under
  **Parents → Google Calendar → Disconnect**. This deletes that account's events and tokens
  from the device and asks Google to revoke the app's access. Your events stay in Google.
- **In Google:** you can remove the app's access at any time at
  <https://myaccount.google.com/permissions>.
- **On a phone:** disconnecting it, on the phone or under **Parents → App → Phones**, erases its
  copy. From the touch screen, that happens the next time the phone's app opens on the home Wi-Fi.
- Deleting the app's `data` folder removes all of its stored data.

## Changes

Changes to this policy will be published in this file in the project's repository.

## Contact

Questions about this policy: email <rchristenhusz@gmail.com>, or open an issue at
<https://github.com/onederlnd/family_calendar/issues>.
