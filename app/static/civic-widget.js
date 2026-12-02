"use strict";

(() => {
  const root = document.querySelector("[data-civic-widget]");
  if (!root) return;
  const launcher = root.querySelector("[data-widget-launcher]");
  const dialog = root.querySelector("[data-widget-dialog]");
  const close = root.querySelector("[data-widget-close]");
  const question = dialog.querySelector("textarea");

  function setOpen(open) {
    dialog.hidden = !open;
    launcher.setAttribute("aria-expanded", String(open));
    launcher.setAttribute("aria-label", open ? "Close Ask Newark" : "Open Ask Newark");
    if (open) {
      (question || dialog).focus({ preventScroll: true });
    } else {
      launcher.focus({ preventScroll: true });
    }
  }

  launcher.hidden = false;
  launcher.addEventListener("click", () => setOpen(dialog.hidden));
  close.addEventListener("click", () => setOpen(false));
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !event.defaultPrevented && !dialog.hidden) {
      event.preventDefault();
      setOpen(false);
    }
  });
})();
