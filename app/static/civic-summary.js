"use strict";

(() => {
  const root = document.querySelector("[data-civic-summaries]");
  if (!root) return;
  const buttons = [...root.querySelectorAll("[data-meeting-summary]")];
  if (!buttons.length) return;
  const requests = new Map();
  const complete = new Set();
  let inFlight = false;
  let accessState = root.dataset.aiState;
  const enabled = root.dataset.aiEnabled === "true";
  const dateFormat = new Intl.DateTimeFormat("en-US", {
    timeZone: "America/New_York", dateStyle: "medium", timeStyle: "short",
  });

  function text(parent, tag, value, className) {
    const element = document.createElement(tag);
    element.textContent = value;
    if (className) element.className = className;
    parent.append(element);
    return element;
  }

  function updateButtons() {
    buttons.forEach((button) => {
      button.disabled = inFlight || !enabled || accessState !== "available"
        || complete.has(button.dataset.meetingId);
    });
  }

  function requestToken() {
    if (typeof crypto.randomUUID === "function") return crypto.randomUUID();
    const bytes = crypto.getRandomValues(new Uint8Array(16));
    bytes[6] = (bytes[6] & 15) | 64;
    bytes[8] = (bytes[8] & 63) | 128;
    const hex = [...bytes].map((value) => value.toString(16).padStart(2, "0")).join("");
    return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
  }

  function when(value) {
    const date = new Date(value);
    return value && Number.isFinite(date.getTime())
      ? dateFormat.format(date) + " America/New_York" : "Not supplied";
  }

  function safeLink(value) {
    try {
      const address = new URL(value);
      const hosts = ["newark.legistar.com", "webapi.legistar.com", "www.newarknj.gov"];
      if (address.protocol !== "https:" || !hosts.includes(address.hostname)
          || address.username || address.password || (address.port && address.port !== "443")) return null;
      return address.href;
    } catch (_error) {
      return null;
    }
  }

  function allowance(usage) {
    if (!usage || !["available", "login_required", "limited", "busy", "unavailable"].includes(usage.state)) return;
    accessState = usage.state;
    const note = root.querySelector("[data-summary-access]");
    const messages = {
      available: "AI previews are available for your account.",
      login_required: "Sign in again to use an AI preview.",
      limited: usage.remaining_requests === null
        ? "The site has reached its daily AI token budget. Source-based drafting remains available."
        : "Your AI allowance is used up. Source-based drafting remains available.",
      busy: "AI is busy. Refresh this page to check availability.",
      unavailable: "AI summaries are unavailable. Source-based drafting remains available.",
    };
    let message = messages[accessState];
    if (Number.isSafeInteger(usage.remaining_requests) && usage.remaining_requests >= 0) {
      message += ` ${usage.remaining_requests} AI requests remaining.`;
    }
    if (Number.isSafeInteger(usage.remaining_tokens) && usage.remaining_tokens >= 0) {
      message += ` Token allowance remaining: ${usage.remaining_tokens}.`;
    }
    if (usage.reset_at) message += " Resets " + when(usage.reset_at) + ".";
    if (note) note.textContent = message;
  }

  function render(result, region, meetingId) {
    if (!result || typeof result.answer !== "string" || !result.answer.trim()
        || result.answer.length > 6000 || !Array.isArray(result.sources)
        || result.sources.length > 5 || !Array.isArray(result.citation_ids)
        || result.citation_ids.length > 5 || typeof result.insufficient_evidence !== "boolean") {
      throw new Error("Unverified preview response");
    }
    const citations = new Set(result.citation_ids);
    const sources = result.sources.filter((source) => source && citations.has(source.chunk_id));
    if ((!result.insufficient_evidence && (!citations.size || sources.length !== citations.size))
        || (result.insufficient_evidence && citations.size)) throw new Error("Unverified citations");
    region.replaceChildren();
    text(region, "h4", result.insufficient_evidence ? "Insufficient evidence" : "Meeting summary preview");
    text(region, "p", result.answer, "meeting-summary-answer");
    text(region, "p", "Selected sources only: one meeting passage and up to four linked agenda passages. This does not establish meeting occurrence, votes or final passage.", "meeting-summary-provenance");
    const model = typeof result.model === "string" ? result.model.slice(0, 100) : "Not supplied";
    text(region, "p", `AI-generated preview · ${model} · Checked ${when(result.checked_at)}. Not saved, shared or published.`, "meeting-summary-provenance");
    if (sources.length) {
      const detail = document.createElement("section");
      detail.className = "meeting-summary-sources";
      text(detail, "h5", "Primary supporting source");
      const list = document.createElement("ol");
      const more = document.createElement("details");
      const moreList = document.createElement("ol");
      moreList.start = 2;
      text(more, "summary", `Show ${sources.length - 1} more sources`);
      sources.forEach((source, index) => {
        const item = document.createElement("li");
        const address = safeLink(source.url);
        const reader = address && typeof window.civicSourcePage === "function"
          ? window.civicSourcePage(source) : null;
        const title = typeof source.title === "string" ? source.title.slice(0, 500) : "Saved public record";
        const heading = text(item, address ? "a" : "strong", title);
        if (address) {
          heading.href = reader || address;
          heading.target = "_blank";
          heading.rel = "noopener noreferrer";
        }
        if (typeof source.text === "string") text(item, "p", source.text.slice(0, 8000), "meeting-summary-excerpt");
        text(item, "p", `Passage ${String(source.chunk_id).slice(0, 160)} · Source version ${Number.isSafeInteger(source.version) ? source.version : "not supplied"} · Fetched ${when(source.fetched_at)} · Publisher update ${when(source.source_updated_at)}.`, "meeting-summary-source-meta");
        (index === 0 ? list : moreList).append(item);
      });
      detail.append(list);
      if (sources.length > 1) {
        more.append(moreList);
        detail.append(more);
      }
      region.append(detail);
    }
    const proceed = text(region, "a", "Use this meeting in Create briefing", "meeting-summary-proceed");
    proceed.href = "#briefing-create";
    proceed.addEventListener("click", () => {
      const select = root.querySelector("#briefing-meeting");
      const mode = root.querySelector("#briefing-method");
      if (select) { select.value = meetingId; select.focus(); }
      if (mode) mode.value = "source";
    });
    region.hidden = false;
    region.focus();
  }

  async function csrf(signal) {
    const saved = root.querySelector('input[name="csrf_token"]');
    if (saved && saved.value) return saved.value;
    const response = await fetch("/api/csrf", { credentials: "same-origin", cache: "no-store", signal });
    if (!response.ok) throw new Error("Secure request unavailable");
    const token = await response.json();
    if (typeof token.csrf_token !== "string" || !token.csrf_token) throw new Error("Secure request unavailable");
    return token.csrf_token;
  }

  buttons.forEach((button) => button.addEventListener("click", async () => {
    if (inFlight || button.disabled) return;
    const meetingId = button.dataset.meetingId;
    const card = button.closest("[data-summary-card]");
    const status = card.querySelector("[data-summary-status]");
    const region = card.querySelector("[data-summary-result]");
    if (!requests.has(meetingId)) requests.set(meetingId, requestToken());
    inFlight = true;
    updateButtons();
    region.setAttribute("aria-busy", "true");
    status.textContent = "Preparing one AI preview from the selected saved passages…";
    const controller = new AbortController();
    const timeout = window.setTimeout(() => controller.abort(), 90000);
    try {
      const token = await csrf(controller.signal);
      const response = await fetch(`/api/civic/meetings/${encodeURIComponent(meetingId)}/summary`, {
        method: "POST", credentials: "same-origin", signal: controller.signal,
        headers: { "Content-Type": "application/json", "X-CSRF-Token": token },
        body: JSON.stringify({ request_token: requests.get(meetingId) }),
      });
      const body = await response.text();
      if (body.length > 150000) throw new Error("Oversized preview response");
      const result = JSON.parse(body);
      allowance(result.usage);
      if (!response.ok) {
        const detail = typeof result.detail === "string" ? result.detail.slice(0, 350) : "The summary request could not be completed.";
        status.textContent = detail + " No automatic retry was made. A retry uses this same request token.";
        button.textContent = "Retry same request";
        return;
      }
      render(result, region, meetingId);
      complete.add(meetingId);
      button.textContent = "Summary shown";
      status.textContent = "Preview ready. Check the cited passages before creating a briefing. No draft was saved.";
    } catch (_error) {
      status.textContent = "The result was not received or could not be verified. No automatic retry was made. Retry same request checks this request token instead of starting an automatic second run.";
      button.textContent = "Retry same request";
    } finally {
      window.clearTimeout(timeout);
      region.removeAttribute("aria-busy");
      inFlight = false;
      updateButtons();
    }
  }));
  updateButtons();
})();
