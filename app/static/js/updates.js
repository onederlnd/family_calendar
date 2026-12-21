// While updating, follow along; the app may restart, so keep asking until it answers.
(function () {
  if (!document.querySelector("[data-running]")) return;
  const msg = document.getElementById("update-message");
  async function poll() {
    try {
      const r = await fetch("/portal/updates/status", { cache: "no-store" });
      if (r.redirected) return location.reload(); // portal locked meanwhile: show the keypad
      if (r.ok) {
        const s = await r.json();
        if (s.state !== "running" && s.state !== "restarting") return location.reload();
        msg.textContent = s.state === "restarting" ? "Back in a minute." : s.message;
      }
    } catch (e) {
      msg.textContent = "Restarting… back in a minute.";
    }
    setTimeout(poll, 2000);
  }
  setTimeout(poll, 1500);
})();
