"""The Google sign-in built into the app ("One-tap Connect").

With these filled in, families connect Google with one button: no Google project of their
own, no .env. Google sends people back to a fixed page (RELAY_URL, docs/oauth/index.html on
GitHub Pages), which forwards them to the address they started from, at home or over
Tailscale. FC_GOOGLE_CLIENT_ID / _SECRET in .env, or a client pasted in Parents -> Calendars,
still win over these.
"""

CLIENT_ID = ""
CLIENT_SECRET = ""
RELAY_URL = "https://onederlnd.github.io/family_calendar/oauth/"
