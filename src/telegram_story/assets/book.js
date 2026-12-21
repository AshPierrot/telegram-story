// Telegram Story: small conveniences. Works offline and sends nothing anywhere.
(() => {
  const KEY = "telegram-story:hide-side";
  const button = document.querySelector("[data-toggle-side]");

  const show = (hide) => {
    document.body.classList.toggle("no-side", hide);
    if (button) button.textContent = hide ? "Show side chats" : "Hide side chats";
  };
  let hidden = false;
  try { hidden = localStorage.getItem(KEY) === "1"; } catch (e) { /* storage off */ }
  show(hidden);

  if (button) {
    button.addEventListener("click", () => {
      hidden = !hidden;
      show(hidden);
      try { localStorage.setItem(KEY, hidden ? "1" : "0"); } catch (e) { /* storage off */ }
    });
  }

  // ← and → move between chapters.
  document.addEventListener("keydown", (event) => {
    if (event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) return;
    if (event.target.closest("input, textarea, select, audio, video, [contenteditable]")) return;
    const rel = event.key === "ArrowLeft" ? "prev" : event.key === "ArrowRight" ? "next" : null;
    const link = rel && document.querySelector(`link[rel="${rel}"]`);
    if (link) window.location.href = link.href;
  });

  // Printing or saving as PDF: open every folded "meanwhile" first.
  window.addEventListener("beforeprint", () => {
    document.querySelectorAll("details").forEach((d) => { d.open = true; });
  });
})();
