"use strict";

(() => {
  const keys = ["snapshot", "council", "meeting", "budget", "census", "economy", "weather"];
  let root;
  let owner;
  let saved;
  let draft;
  let editing = false;
  let pending = false;

  function clone(value) { return JSON.parse(JSON.stringify(value)); }

  function fromDOM(node) {
    return {
      revision: Number(node.dataset.layoutRevision),
      widgets: [...node.querySelectorAll("[data-dashboard-widget]")].map((widget) => ({
        key: widget.dataset.widgetKey, hidden: widget.hidden,
        width: widget.dataset.widgetWidth,
      })),
    };
  }

  function checked(value) {
    if (!value || !Number.isSafeInteger(value.revision) || value.revision < 0
        || !Array.isArray(value.widgets) || value.widgets.length !== keys.length) {
      throw new Error("The saved layout could not be checked.");
    }
    const seen = new Set();
    for (const widget of value.widgets) {
      if (!widget || !keys.includes(widget.key) || seen.has(widget.key)
          || typeof widget.hidden !== "boolean" || !["standard", "wide"].includes(widget.width)) {
        throw new Error("The saved layout could not be checked.");
      }
      seen.add(widget.key);
    }
    return { revision: value.revision, widgets: value.widgets.map(({ key, hidden, width }) => ({ key, hidden, width })) };
  }

  function status(message) {
    const node = root.querySelector("[data-layout-status]");
    if (node) node.textContent = message;
  }

  function stamp(revision) {
    root.dataset.layoutRevision = String(revision);
    root.dataset.revision = root.dataset.feedRevision + ":" + revision + ":" + owner;
  }

  function apply(layout) {
    const grid = root.querySelector("[data-dashboard-grid]");
    const nodes = new Map([...grid.children].map((node) => [node.dataset.widgetKey, node]));
    const visible = layout.widgets.filter((widget) => !widget.hidden).map((widget) => widget.key);
    for (const widget of layout.widgets) {
      const node = nodes.get(widget.key);
      if (!node) continue;
      node.hidden = widget.hidden;
      node.dataset.widgetWidth = widget.width;
      const control = node.querySelector("[data-widget-controls]");
      if (control) {
        control.hidden = !editing;
        control.querySelector("[data-widget-size]").value = widget.width;
        control.querySelector("[data-widget-size]").disabled = pending;
        control.querySelector("[data-widget-hide]").disabled = pending;
        control.querySelector("[data-widget-up]").disabled = pending || visible.indexOf(widget.key) <= 0;
        control.querySelector("[data-widget-down]").disabled = pending || visible.indexOf(widget.key) === visible.length - 1;
      }
      grid.append(node);
    }
    root.dataset.layoutEditing = String(editing);
    const edit = root.querySelector("[data-layout-edit]");
    if (edit) {
      edit.hidden = editing;
      edit.disabled = pending || root.dataset.layoutEditable !== "true";
      root.querySelector("[data-layout-save]").hidden = !editing;
      root.querySelector("[data-layout-cancel]").hidden = !editing;
      root.querySelector("[data-layout-save]").disabled = pending;
      root.querySelector("[data-layout-cancel]").disabled = pending;
    }
  }

  function bind() {
    const incoming = document.querySelector("[data-live-dashboard]");
    if (!incoming) return;
    const changedOwner = owner && owner !== incoming.dataset.layoutOwner;
    root = incoming;
    if (changedOwner || root.dataset.layoutEditable !== "true") {
      editing = false;
      pending = false;
      draft = null;
    }
    owner = root.dataset.layoutOwner;
    if (!editing) saved = checked(fromDOM(root));
    apply(editing ? draft : saved);
  }

  function accountChanged() {
    editing = false;
    draft = null;
    root.dataset.layoutEditable = "false";
    apply(saved);
    status("The signed-in account changed. Reload this page before customizing its dashboard.");
  }

  async function save() {
    if (pending || !editing) return;
    pending = true;
    apply(draft);
    status("Saving your dashboard layout…");
    const controller = new AbortController();
    const timer = window.setTimeout(() => controller.abort(), 15000);
    try {
      const csrfResponse = await fetch("/api/csrf", {
        credentials: "same-origin", cache: "no-store", signal: controller.signal,
      });
      if (!csrfResponse.ok) throw new Error();
      const token = await csrfResponse.json();
      const response = await fetch("/api/preferences/dashboard", {
        method: "POST", credentials: "same-origin", signal: controller.signal,
        headers: {
          "Content-Type": "application/json", "X-CSRF-Token": token.csrf_token,
          "X-Dashboard-Owner": owner,
        },
        body: JSON.stringify(draft),
      });
      const result = await response.json();
      if (result.account_changed || response.status === 401) {
        accountChanged();
        return;
      }
      if (!response.ok) {
        status(response.status === 409
          ? "Another tab changed your dashboard. Your preview is kept. Cancel changes to load the saved layout."
          : "The layout could not be saved. Your preview is kept; try again or use dashboard settings.");
        return;
      }
      saved = checked(result);
      editing = false;
      draft = null;
      stamp(saved.revision);
      apply(saved);
      status("Your dashboard layout is saved.");
    } catch {
      status("The save could not be confirmed. Your preview is kept. Cancel changes to check the saved layout.");
    } finally {
      window.clearTimeout(timer);
      pending = false;
      apply(editing ? draft : saved);
    }
  }

  async function cancel() {
    if (pending || !editing) return;
    pending = true;
    apply(draft);
    const controller = new AbortController();
    const timer = window.setTimeout(() => controller.abort(), 15000);
    try {
      const response = await fetch("/api/preferences/dashboard", {
        credentials: "same-origin", cache: "no-store", signal: controller.signal,
      });
      if (response.status === 401) { accountChanged(); return; }
      if (!response.ok) throw new Error();
      const result = await response.json();
      if (result.owner_marker !== owner) { accountChanged(); return; }
      saved = checked(result);
      editing = false;
      draft = null;
      stamp(saved.revision);
      status("Saved layout restored. Your preview changes were discarded.");
    } catch {
      status("The saved layout could not be checked. Your preview is kept.");
    } finally {
      window.clearTimeout(timer);
      pending = false;
      apply(editing ? draft : saved);
    }
  }

  document.addEventListener("click", (event) => {
    const button = event.target.closest("button");
    if (!root || !button || !root.contains(button) || pending) return;
    if (button.matches("[data-layout-edit]") && root.dataset.layoutEditable === "true") {
      editing = true;
      draft = clone(saved);
      apply(draft);
      status("Preview changes with Up, Down, Width and Hide. Save or cancel when finished. Source cards keep their current readings while you edit.");
      root.querySelector("[data-layout-save]").focus();
    } else if (button.matches("[data-layout-save]")) {
      save();
    } else if (button.matches("[data-layout-cancel]")) {
      cancel();
    } else if (editing && button.matches("[data-widget-up], [data-widget-down], [data-widget-hide]")) {
      const node = button.closest("[data-dashboard-widget]");
      const index = draft.widgets.findIndex((widget) => widget.key === node.dataset.widgetKey);
      const widget = draft.widgets[index];
      if (button.matches("[data-widget-hide]")) {
        widget.hidden = true;
        apply(draft);
        root.querySelector("[data-layout-save]").focus();
        status(node.dataset.widgetLabel + " is hidden in this preview. Save the layout to keep it hidden.");
        return;
      }
      const direction = button.matches("[data-widget-up]") ? -1 : 1;
      let target = index + direction;
      while (target >= 0 && target < draft.widgets.length && draft.widgets[target].hidden) target += direction;
      if (target < 0 || target >= draft.widgets.length) return;
      draft.widgets.splice(index, 1);
      draft.widgets.splice(target, 0, widget);
      apply(draft);
      (button.disabled ? root.querySelector("[data-layout-save]") : button).focus();
      status(node.dataset.widgetLabel + " moved in the preview. Save the layout to keep this order.");
    }
  });

  document.addEventListener("change", (event) => {
    if (!editing || pending || !root.contains(event.target) || !event.target.matches("[data-widget-size]")) return;
    const node = event.target.closest("[data-dashboard-widget]");
    const widget = draft.widgets.find((item) => item.key === node.dataset.widgetKey);
    if (!["standard", "wide"].includes(event.target.value)) return;
    widget.width = event.target.value;
    apply(draft);
    event.target.focus();
    status(node.dataset.widgetLabel + " width changed in the preview. Save the layout to keep it.");
  });

  document.addEventListener("civic:dashboard-updated", bind);
  bind();
})();
