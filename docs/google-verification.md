# Getting the built-in Google sign-in verified

Until Google verifies the app, families who connect Google see a yellow
"Google hasn't verified this app" screen. They have to click **Advanced → Go to Family Calendar
(unsafe)** to get past it. Only 100 accounts can connect while it's unverified. Verification
removes that screen and the 100-account limit.

The app asks only for **sensitive** calendar permissions, not **restricted** ones. So Google
reviews it by hand (usually a few days to a few weeks), but there is no paid security
assessment.

This is for whoever owns the Google Cloud project behind the built-in sign-in
(`app/google_client.py`). Families using their own keys don't need any of it.

## 1. Before you send it

- [ ] **Home page and privacy page are live.** They're at `https://onederlnd.github.io/family_calendar/`
      and `…/privacy/`, published from the `docs/` folder by GitHub Pages.
- [ ] **The privacy page has a real contact address.** Replace `[contact email]` in
      `docs/privacy/index.html` with the address families can write to. Google rejects
      placeholder text.
- [ ] **You own the home page's domain in Google's eyes.** In
      [Google Search Console](https://search.google.com/search-console), add the URL-prefix
      property `https://onederlnd.github.io/family_calendar/`. Pick the **HTML tag** method, then
      paste the `<meta name="google-site-verification" …>` line into the `<head>` of
      `docs/index.html`. Push it and click Verify. Use the same Google account as the Cloud
      project.
- [ ] **The consent screen matches the app.** In Google Cloud → **Google Auth Platform**:
  - **Branding:** app name *Family Calendar*, a support email, the 120×120 logo, the home page
    and privacy links above, and authorized domain `onederlnd.github.io`.
  - **Data Access:** add exactly the permissions the app asks for. Remove any others.

    | Permission | Why the app needs it (paste into "How will the scopes be used?") |
    |---|---|
    | `openid`, `…/auth/userinfo.email` | To show which Google account is connected, so a family with several accounts can tell them apart. |
    | `…/auth/calendar.readonly` | To list the person's calendars so they can pick which ones appear on the family's wall screen. |
    | `…/auth/calendar.events` | To show the chosen calendars' events on the wall screen, and to save events the family adds or changes on the screen back to their Google Calendar. |
    | `…/auth/calendar.calendars` | To create a calendar for a family member who doesn't have one (for example a child), and to rename or delete only calendars the app created. |
    | `…/auth/calendar.calendarlist` | To set a family member's calendar color to their color in the app, so it looks the same on the wall and in Google Calendar. |

- [ ] **Publishing status is "In production"** (Audience page), not Testing.

## 2. The demo video

Google asks for an unlisted YouTube video, 2–4 minutes, that shows the sign-in and each
permission in use. Record the screen of a PC running the calendar, with a test Google account.
Don't show family members' real names.

1. **Show the address bar** with the app's home page, then open the calendar on the PC.
2. **Parents → Google → Connect.** On Google's screen, slowly show the **app name** and the
   **client ID** in the address bar (`client_id=…`). Then show each permission listed and click
   Allow.
3. **Email:** back in the app, point at the connected account's email on the Google page.
4. **calendar.readonly:** the list of that account's calendars, picking which ones show (the
   *Who* buttons).
5. **calendar.events:** an event from Google showing on the Week page. Then add an event on the
   wall and show it appear in Google Calendar in another tab. Edit and delete it the same way.
6. **calendar.calendars:** **+ Make a Calendar for [a child]**, then show the new calendar in
   Google Calendar.
7. **calendar.calendarlist:** show that new calendar has the child's color in Google Calendar.
8. **Disconnect:** Parents → Google → Disconnect, and say the stored sign-in is deleted.

## 3. Send it

Google Auth Platform → **Verification Center → Prepare for verification**. Fill in the
reasons from the table, paste the video link, and submit. Google replies by email, often with
a question or two. Answer in the same thread.

## While it waits

The app works the whole time. Families just see the yellow screen when connecting. The
Google step in setup already tells them what to click.

When you add a permission later, the consent screen and this table must change with it,
and Google reviews the new permission. Accounts connected before that keep working, but
need to reconnect to allow the new permission. (Calendar colors are like that: older
connections just keep their colors until they reconnect.)
