# Setting up Google Calendar sync

The app needs its own Google sign-in credentials (an "OAuth client") before anyone in the
family can connect a Google account. You do this once, in about 10 minutes. It's free.

**Easiest:** open **Parents → Calendars** in the app. It walks you through the same steps
with links straight to each Google page and copy buttons for every value, and you paste the
Client ID and secret right there (no `.env`, no restart). The steps below are the long version.

> Google reorganizes its Cloud Console now and then, so menu names may differ slightly
> from what's written here. The pieces you need are always the same: a project, the Google
> Calendar API turned on, a consent screen, and a "Web application" OAuth client.

## 1. Create a project

1. Go to <https://console.cloud.google.com/> and sign in with your Google account.
2. Use the project picker at the top → **New project**. Name it `Family Calendar` → **Create**.
3. Make sure the new project is selected in the picker.

## 2. Turn on the Google Calendar API

1. Open **APIs & Services → Library**.
2. Search for **Google Calendar API** → open it → **Enable**.

## 3. Set up the consent screen

This is what people see when they connect their account.

1. Open **Google Auth Platform** (it may also appear as **APIs & Services → OAuth consent
   screen**) → **Get started**.
2. **App name:** `Family Calendar`. **User support email:** your email.
3. **Audience:** choose **External**.
4. **Contact information:** your email. Agree to the policy → **Create**.

### Publish it (important)

If the app stays in **Testing**, Google disconnects everyone after **7 days**. To publish:

1. Open **Branding** and fill in:
   - **Application home page:** `https://github.com/onederlnd/family_calendar`
   - **Application privacy policy link:**
     `https://github.com/onederlnd/family_calendar/blob/main/PRIVACY.md`
   - **Authorized domains:** add `github.com` if Google asks for it.
   - Leave the **logo empty**. A logo makes Google require a review before the app works.
   - **Save**.
2. Open **Audience** → **Publish app** → **Confirm**. The status should say **In production**.

Publishing doesn't list the app anywhere. Google just shows a warning screen when someone
connects (see step 6), because the app hasn't been through Google's review. That's normal
for a personal app. Ignore any "Prepare for verification" prompts.

When someone connects, Google lists what the app asks for: seeing calendars, changing
events, and creating, renaming and deleting calendars. Leave them all ticked. Without the
last one everything still syncs, but calendars can't be added or deleted from the app.

**Not ready to publish?** Stay in Testing and add each family member's Google address under
**Audience → Test users**. Everything works, but connections need renewing every 7 days.

## 4. Create the OAuth client

1. Open **Google Auth Platform → Clients** (or **APIs & Services → Credentials → Create
   credentials → OAuth client ID**).
2. **Application type:** **Web application**. **Name:** `Family Calendar`.
3. Under **Authorized redirect URIs**, add exactly:

   ```
   http://localhost:8000/portal/google/callback
   ```

   (See "Using it on the Raspberry Pi" below for the Pi.)
4. **Create**. Copy the **Client ID** and **Client secret**. Keep the secret private.

## 5. Give the app the credentials

Paste the **Client ID** and **Client secret** in **Parents → Calendars** → **Save and Check**.
The app asks Google right away whether they belong together, and keeps the secret encrypted.

Or, instead, put them in `.env` in the project folder (copy `.env.example` to `.env` first)
and restart the app:

```
FC_GOOGLE_CLIENT_ID=1234567890-abc.apps.googleusercontent.com
FC_GOOGLE_CLIENT_SECRET=GOCSPX-...
```

Ones saved in the app win over `.env`.

**Connecting from phones and tablets:** Google only accepts `http://localhost:8000` or an
https address. With the Tailscale https link (docs/windows-setup.md), open Parents →
Calendars → **Change or see the steps** from that link: it shows a second redirect URI to add
in step 4. Then parents can connect from their own phones.

## 6. Connect accounts

1. On the wall (or your browser), tap **Parents**, unlock, then **Google Calendar → Manage**.
2. Choose whose account it is → **Connect with Google**.
3. Sign in. Google warns **"Google hasn't verified this app"**: tap **Advanced → Go to
   Family Calendar (unsafe)**. It's your own app, so this is expected.
4. Allow access to calendars. You'll come back to the settings page.

Each person can connect their own Google account the same way.

## 7. Choose calendars

On the Google Calendar settings page:

- **Show:** which calendars appear on the wall. At first only each account's main calendar
  is on.
- **Whose:** colors that calendar's events with that family member's color.
- **New events:** the calendar that events added on the wall are saved to by default.
  When adding an event you can pick another calendar, or **Only on this wall**.

Calendars marked **read-only** (shared with view-only access, holidays, etc.) are shown but
can't be edited from the wall.

## How sync behaves

- Sync runs every 5 minutes (`FC_GOOGLE_SYNC_MINUTES`), and within a few seconds after
  anything is added, changed or deleted on the wall. **Sync now** runs it immediately.
- After the first sync, only changes are downloaded.
- If the same event is changed in both places before a sync, the **most recent edit wins**.
- Repeating events from Google show as their individual occurrences. Editing or deleting one
  on the wall changes just that occurrence. (Creating repeating events on the wall isn't
  supported yet.)
- Only events from 90 days ago to about a year ahead are kept on the wall.
- Disconnecting an account removes its events from the wall, not from Google.

## Using it on the Raspberry Pi

Google only allows plain `http://` redirect addresses for `localhost`. So:

- **Simplest:** connect accounts from the Pi's own screen. The app runs there, so
  `http://localhost:8000` works as-is. You'll need the on-screen keyboard once per account.
- **From phones or laptops:** give the Pi an `https://` address, for example with
  [Tailscale Serve](https://tailscale.com/kb/1312/serve), which gives a name like
  `https://family-pi.your-tailnet.ts.net`. Then:
  1. Add `https://family-pi.your-tailnet.ts.net/portal/google/callback` as another
     **Authorized redirect URI** in step 4.
  2. Set `FC_PUBLIC_URL=https://family-pi.your-tailnet.ts.net` in the Pi's `.env` (`sudo nano /opt/family-calendar/.env`).
  3. Connect accounts while using that address.

## Troubleshooting

- **"redirect_uri_mismatch"**: the address in step 4 must exactly match
  `FC_PUBLIC_URL` + `/portal/google/callback`, including `http`/`https` and the port.
- **"Needs reconnecting"** on an account: the person changed their Google password, removed
  the app's access, or the app was left in Testing for 7 days. Connect the account again.
- **Tokens:** Google tokens are stored encrypted in the database. The key is
  `data/secret.key`. If that file is lost, everyone just reconnects.

## One-tap Connect (a sign-in built into the app)

`app/google_client.py` has room for one Google sign-in built into the app. When it's filled
in, families skip all of the above: Parents → Calendars shows just **Connect with Google**,
from any device at home or over Tailscale. It's filled in; for it to work:

1. Make the client as in steps 1–4, and under **Authorized redirect URIs** add
   `https://onederlnd.github.io/family_calendar/oauth/`.
2. Make sure the sign-in screen is **In production** (step 3), or connections end after 7 days.
3. On GitHub: **Settings → Pages → Deploy from a branch → main, /docs**. The return page is
   `docs/oauth/index.html`. It forwards the sign-in only to home addresses (localhost,
   10.x, 192.168.x, 172.16–31.x, `.local`) and Tailscale names (`.ts.net`).
4. The Client ID and secret are in `app/google_client.py` (to use another client, change them there).

Keep in mind: the repository is public, so the secret would be too. Until Google reviews
the app, it allows 100 people in total to connect, and shows the "isn't verified" screen.

A Client ID and secret in `.env` (even the same ones), or pasted in Parents → Calendars, still
win and keep the usual way back (`http://localhost:8000/...`). Set `FC_GOOGLE_USE_RELAY=1` to send your own
client through the return page too (add the address in step 1 to it).
