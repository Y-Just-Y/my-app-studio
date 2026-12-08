"use strict";

(() => {
  const form = document.querySelector("[data-appearance-settings]");
  const palette = document.querySelector("[data-civic-dark-palette]");
  if (!form || !palette) return;

  const choices = form.elements.appearance;
  const message = form.querySelector("[data-appearance-status]");
  const media = { auto: "(prefers-color-scheme: dark)", light: "not all", dark: "all" };
  let saved = choices.value;
  let saving = false;
  let changed = false;

  function preview(mode) {
    document.documentElement.dataset.theme = mode;
    palette.media = media[mode];
  }

  async function saveChanges() {
    if (saving) return;
    saving = true;
    try {
      // Radio changes can arrive during a save. Send the newest choice next.
      while (changed) {
        changed = false;
        const mode = choices.value;
        const controller = new AbortController();
        const timeout = window.setTimeout(() => controller.abort(), 15000);
        message.textContent = "Saving appearance…";
        try {
          const response = await fetch(form.action, {
            method: "POST", credentials: "same-origin", cache: "no-store",
            redirect: "error", signal: controller.signal,
            headers: { Accept: "application/json" },
            body: new URLSearchParams(new FormData(form)),
          });
          if (!response.ok) throw new Error();
          const result = await response.json();
          if (result.appearance !== mode) throw new Error();
          saved = mode;
          if (!changed) message.textContent = "Appearance saved.";
        } catch {
          if (!changed) {
            choices.value = saved;
            preview(saved);
            message.textContent = "Couldn’t confirm the change. Reload settings to check your saved appearance, or choose a theme to try again.";
          }
        } finally {
          window.clearTimeout(timeout);
        }
      }
    } finally {
      saving = false;
    }
  }

  function select() {
    if (!Object.hasOwn(media, choices.value)) return;
    preview(choices.value);
    changed = true;
    saveChanges();
  }

  form.addEventListener("change", select);
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    select();
  });
  form.querySelector("[type=submit]").hidden = true;
})();
