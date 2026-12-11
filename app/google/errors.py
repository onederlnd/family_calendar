class GoogleError(Exception):
    """Something went wrong talking to Google."""


class GoogleAuthError(GoogleError):
    """Google no longer accepts this account's sign-in; the person must reconnect."""


class SyncTokenExpired(GoogleError):
    """Google forgot our place in the change list; do a full sync."""
