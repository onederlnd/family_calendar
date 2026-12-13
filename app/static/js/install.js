// Installable app (Add to Home Screen / Install app). Browsers only allow this on https
// or localhost, so on a plain http address it's skipped and the app works as before.
if ("serviceWorker" in navigator && window.isSecureContext) navigator.serviceWorker.register("/sw.js");
