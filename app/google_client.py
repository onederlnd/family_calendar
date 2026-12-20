"""The Google sign-in built into the app ("One-tap Connect").

With these filled in, families connect Google with one button: no Google project of their
own, no .env. Google sends people back to a fixed page (RELAY_URL, docs/oauth/index.html on
GitHub Pages), which forwards them to the address they started from, at home or over
Tailscale. FC_GOOGLE_CLIENT_ID / _SECRET in .env, or a client pasted in Parents -> Calendars,
still win over these (and keep the usual way back).

This repository is public, so this secret is too. Until Google reviews the app it allows 100
people in total to connect. Replace these with a new client from Google if they're ever misused.
"""

CLIENT_ID = "456778859295-s98ea1dbb0acrrp3f5hsjuf7q58j79cc.apps.googleusercontent.com"
CLIENT_SECRET = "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"
RELAY_URL = "https://onederlnd.github.io/family_calendar/oauth/"
