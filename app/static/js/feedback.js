// Send Feedback (Parents -> App -> About): the "How's It Going?" pop-up. Send opens the mail app
// with the note filled in; on the wall, which has no mail app, it shows a QR code for the same
// email instead (made by the server: /portal/feedback/qr).
(() => {
  const pop = document.getElementById("feedback-pop");
  if (!pop) return;
  const form = pop.querySelector("[data-feedback-form]");
  const qr = pop.querySelector("[data-feedback-qr]");
  const qrCode = pop.querySelector("[data-feedback-qr-code]");
  const send = pop.querySelector("[data-feedback-send]");
  const cancel = form.querySelector(".btn[data-pop-close]");
  const FACES = { "😍": "Love It", "🙂": "Good", "😐": "Okay", "😟": "Not Great", "🐞": "Something's Broken" };

  const reset = () => { qr.hidden = true; qrCode.replaceChildren(); send.hidden = false; cancel.textContent = "Cancel"; };

  document.querySelectorAll("[data-feedback-open]").forEach((btn) => btn.addEventListener("click", () => {
    reset();
    window.FCPop ? FCPop.open(pop, btn) : pop.showModal();
  }));

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const face = form.querySelector('input[name="face"]:checked')?.value || "";
    const text = form.querySelector('textarea[name="text"]').value.trim();
    const { to, version, screen } = pop.dataset;
    if ("wall" in pop.dataset) {
      const data = new URLSearchParams({ face, text, screen });
      try {
        const resp = await fetch("/portal/feedback/qr", { method: "POST", body: data });
        if (!resp.ok) throw new Error(resp.status);
        qrCode.innerHTML = await resp.text(); // an SVG the server made
        qr.hidden = false;
        send.hidden = true;
        cancel.textContent = "Done";
      } catch (err) {
        qrCode.textContent = "Couldn't make the code. Try again in a moment.";
        qr.hidden = false;
      }
      return;
    }
    const body = [face ? `${face} ${FACES[face] || ""}`.trim() : "", "", text, "",
                  `Version: ${version}`, `Screen: ${screen}`].join("\n").trim() + "\n";
    const subject = `Family Calendar feedback ${version}`.trim();
    location.href = `mailto:${encodeURIComponent(to).replace("%40", "@")}?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`;
    window.FCPop ? FCPop.close(pop) : pop.close();
  });
})();
