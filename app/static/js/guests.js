// Guests screen: the Wi-Fi password stays hidden until someone taps to see it.
document.querySelectorAll(".reveal").forEach((b) => b.addEventListener("click", () => {
  const shown = b.classList.toggle("shown");
  b.textContent = shown ? b.dataset.secret : "Show password";
}));
