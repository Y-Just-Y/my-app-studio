"use strict";

(() => {
  const root = document.querySelector("[data-civic-widget]");
  if (!root) return;
  const launcher = root.querySelector("[data-widget-launcher]");
  const dialog = root.querySelector("[data-widget-dialog]");
  const close = root.querySelector("[data-widget-close]");
  const question = dialog.querySelector("textarea");
  const expand = root.querySelector("[data-widget-expand]");
  const backdrop = root.querySelector("[data-widget-backdrop]");
  const chat = dialog.querySelector("[data-civic-chat]");
  const background = new Map();
  let expanded = false;

  function notifyView() {
    chat.dispatchEvent(new Event("civic:chat-view-changed"));
  }

  function setExpanded(value) {
    expanded = value;
    root.classList.toggle("is-expanded", expanded);
    document.body.classList.toggle("civic-chat-expanded", expanded);
    dialog.setAttribute("aria-modal", String(expanded));
    expand.setAttribute("aria-expanded", String(expanded));
    expand.textContent = expanded ? "Compact view" : "Full view";
    backdrop.hidden = !expanded;
    launcher.hidden = expanded;
    if (expanded) {
      for (const element of document.body.children) {
        if (element !== root && element.tagName !== "SCRIPT" && !background.has(element)) {
          background.set(element, element.inert);
          element.inert = true;
        }
      }
    } else {
      background.forEach((inert, element) => { element.inert = inert; });
      background.clear();
    }
    notifyView();
  }

  function setOpen(open) {
    dialog.hidden = !open;
    launcher.setAttribute("aria-expanded", String(open));
    launcher.setAttribute("aria-label", open ? "Close Ask Newark" : "Open Ask Newark");
    if (open) {
      (question || dialog).focus({ preventScroll: true });
    } else {
      setExpanded(false);
      launcher.focus({ preventScroll: true });
    }
    notifyView();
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
  expand.addEventListener("click", (event) => {
    // Modifier clicks retain the normal link to a separate, empty /ask page.
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button) return;
    event.preventDefault();
    setExpanded(!expanded);
    expand.focus({ preventScroll: true });
  });
  backdrop.addEventListener("click", () => {
    setExpanded(false);
    expand.focus({ preventScroll: true });
  });
  document.addEventListener("keydown", (event) => {
    if (event.defaultPrevented || dialog.hidden) return;
    if (event.key === "Escape") {
      event.preventDefault();
      if (expanded) {
        setExpanded(false);
        expand.focus({ preventScroll: true });
      } else setOpen(false);
    } else if (event.key === "Tab" && expanded) {
      const controls = [...dialog.querySelectorAll(
        "a[href],button,textarea,select,summary,[tabindex]"
      )].filter((element) => !element.disabled && element.tabIndex >= 0 && element.getClientRects().length);
      const first = controls[0] || dialog;
      const last = controls[controls.length - 1] || dialog;
      if (!controls.includes(document.activeElement)
          || (event.shiftKey && document.activeElement === first)
          || (!event.shiftKey && document.activeElement === last)) {
        event.preventDefault();
        (event.shiftKey ? last : first).focus();
      }
    }
  });
})();
