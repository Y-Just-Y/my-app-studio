"use strict";

(() => {
  const root = document.querySelector("[data-civic-widget]");
  if (!root) return;
  const launcher = root.querySelector("[data-widget-launcher]");
  const dialog = root.querySelector("[data-widget-dialog]");
  const close = root.querySelector("[data-widget-close]");
  const question = dialog.querySelector("textarea");
  const chat = dialog.querySelector("[data-civic-chat]");

  function setOpen(open) {
    dialog.hidden = !open;
    launcher.setAttribute("aria-expanded", String(open));
    launcher.setAttribute("aria-label", open ? "Close Ask Newark" : "Open Ask Newark");
    if (open) {
      (question || dialog).focus({ preventScroll: true });
    } else {
      launcher.focus({ preventScroll: true });
    }
    chat.dispatchEvent(new Event("civic:chat-view-changed"));
  }

  launcher.hidden = false;
  launcher.addEventListener("click", () => setOpen(dialog.hidden));
  document.addEventListener("click", (event) => {
    const link = event.target.closest("[data-ask-newark-question]");
    if (!link || event.defaultPrevented || event.metaKey || event.ctrlKey
        || event.shiftKey || event.altKey || event.button) return;
    event.preventDefault();
    if (question && !question.value.trim() && link.dataset.askNewarkQuestion) {
      question.value = link.dataset.askNewarkQuestion;
      question.dispatchEvent(new Event("input", { bubbles: true }));
    }
    setOpen(true);
  });
  close.addEventListener("click", () => setOpen(false));
  document.addEventListener("keydown", (event) => {
    if (!dialog.hidden && !event.defaultPrevented && event.key === "Escape") {
      event.preventDefault();
      setOpen(false);
    }
  });
})();
