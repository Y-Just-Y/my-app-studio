"use strict";

(() => {
  const root = document.querySelector("[data-civic-chat]");
  if (!root) return;

  const form = root.querySelector("[data-question-form]");
  const question = form.querySelector("textarea");
  const mode = form.elements.mode;
  const aiOption = mode.querySelector('option[value="ai"]');
  const transcript = root.querySelector("[data-transcript]");
  const status = root.querySelector("[data-chat-status]");
  const submit = form.querySelector("button[type=submit]");
  const accessPanel = root.querySelector("[data-ai-access]");
  const accessMessage = root.querySelector("[data-ai-access-message]");
  const quota = root.querySelector("[data-ai-quota]");
  const login = root.querySelector("[data-ai-login]");
  const refresh = root.querySelector("[data-refresh-allowance]");
  const examples = [...root.querySelectorAll("[data-question]")];
  const meetingPanel = root.querySelector("[data-meeting-context]");
  const meetingLink = root.querySelector("[data-meeting-context-link]");
  const clearMeeting = root.querySelector("[data-clear-meeting-context]");
  const states = new Set(["available", "login_required", "limited", "busy", "unavailable"]);
  const numbers = new Intl.NumberFormat("en-US");
  const dates = new Intl.DateTimeFormat("en-US", {
    timeZone: "America/New_York", month: "short", day: "numeric", year: "numeric",
    hour: "numeric", minute: "2-digit", timeZoneName: "short",
  });
  let inFlight = false;
  let refreshing = false;
  let draftRevision = 0;
  let retryAttempt = null;
  let meetingContext = null;
  let pendingReply = null;
  let pendingMode = null;
  let evidenceCount = 0;
  class RequestProblem extends Error {}

  function count(value) {
    if (value === null || value === undefined || value === "") return null;
    const number = Number(value);
    return Number.isSafeInteger(number) && number >= 0 ? number : null;
  }

  function text(value, fallback = "") {
    return typeof value === "string" && value.trim() ? value.trim() : fallback;
  }

  function normalizedAccess(value) {
    return {
      state: states.has(value.state) ? value.state : "unavailable",
      remaining_requests: count(value.remaining_requests),
      remaining_tokens: count(value.remaining_tokens),
      reset_at: text(value.reset_at),
      retry_after_seconds: count(value.retry_after_seconds),
    };
  }

  let access = normalizedAccess({
    state: root.dataset.aiAuthenticated === "true" ? root.dataset.aiState : "login_required",
    remaining_requests: root.dataset.aiRemainingRequests,
    remaining_tokens: root.dataset.aiRemainingTokens,
    reset_at: root.dataset.aiResetAt,
    retry_after_seconds: root.dataset.aiRetryAfterSeconds,
  });

  function dateLabel(value) {
    const raw = text(value);
    if (!raw) return "Not provided";
    // A year or calendar date must not become a fabricated local timestamp.
    if (!/^\d{4}-\d{2}-\d{2}T/.test(raw)) return raw;
    const date = new Date(raw);
    return Number.isFinite(date.getTime()) ? dates.format(date) : "Not provided";
  }

  function freeLimitMessage(headers) {
    const message = "Saved-record chat has reached its public request limit.";
    const seconds = count(headers.get("Retry-After"));
    const serverTime = Date.parse(headers.get("Date"));
    const now = Number.isFinite(serverTime) ? serverTime : Date.now();
    const retry = new Date(now + seconds * 1000);
    return seconds !== null && Number.isFinite(retry.getTime())
      ? message + " Try again after " + dates.format(retry) + " (Newark time)."
      : message + " Please try again later.";
  }

  function checkedMeetingContext(value) {
    if (!value || typeof value !== "object" || Array.isArray(value)
        || typeof value.source_id !== "string"
        || !/^newark-meeting-[1-9][0-9]{0,12}$/.test(value.source_id)
        || typeof value.version !== "number" || !Number.isInteger(value.version)
        || value.version < 1 || value.version > 2147483647
        || typeof value.title !== "string" || !value.title.trim() || value.title.length > 500
        || typeof value.profile_url !== "string") return null;
    const profile = "/meetings/" + value.source_id;
    try {
      const address = new URL(value.profile_url, window.location.origin);
      if (address.origin !== window.location.origin || address.username || address.password
          || address.pathname !== profile || address.search || address.hash) return null;
    } catch { return null; }
    return { source_id: value.source_id, version: value.version,
      title: value.title.trim(), profile_url: profile };
  }

  function renderMeetingContext() {
    meetingPanel.hidden = !meetingContext;
    meetingLink.textContent = meetingContext ? meetingContext.title : "";
    if (meetingContext) meetingLink.setAttribute("href", meetingContext.profile_url);
    else meetingLink.removeAttribute("href");
    clearMeeting.disabled = inFlight || refreshing;
  }

  const meetingSeed = root.querySelector("[data-meeting-seed]");
  if (meetingSeed && /^[1-9][0-9]{0,9}$/.test(meetingSeed.dataset.meetingSourceVersion || "")) {
    meetingContext = checkedMeetingContext({
      source_id: meetingSeed.dataset.meetingSourceId,
      version: Number(meetingSeed.dataset.meetingSourceVersion),
      title: meetingSeed.dataset.meetingTitle,
      profile_url: "/meetings/" + meetingSeed.dataset.meetingSourceId,
    });
  }

  function isRetry() {
    return retryAttempt && mode.value === "ai" && question.value.trim() === retryAttempt.text
      && (meetingContext?.source_id || null) === (retryAttempt.meeting?.source_id || null)
      && (meetingContext?.version || null) === (retryAttempt.meeting?.version || null);
  }

  function updateControls() {
    aiOption.disabled = access.state !== "available";
    mode.disabled = inFlight;
    examples.forEach((button) => { button.disabled = inFlight; });
    refresh.disabled = inFlight || refreshing;
    submit.disabled = inFlight || refreshing || (mode.value === "ai" && access.state !== "available");
    submit.textContent = inFlight
      ? (mode.value === "ai" ? "Preparing AI answer…" : "Checking records…")
      : mode.value === "ai"
        ? (isRetry() ? "Retry this AI request" : "Generate AI answer")
        : "Ask the records";
    form.setAttribute("aria-busy", String(inFlight));
    root.querySelector("[data-chat-badge]").textContent = mode.value === "search"
      ? "Saved records · free" : access.state === "available" ? "AI available" : "AI unavailable";
    renderMeetingContext();
  }

  function renderAccess() {
    const messages = {
      available: "AI answers are available for your account.",
      login_required: "Saved-record answers are free. Sign in to use AI answers.",
      limited: access.remaining_requests === null
        ? "The site has reached its daily AI token budget." : "Your AI allowance is used up.",
      busy: "AI answers are busy.",
      unavailable: "AI answers are temporarily unavailable.",
    };
    root.dataset.aiState = access.state;
    accessPanel.dataset.state = access.state;
    accessMessage.textContent = messages[access.state];
    login.hidden = access.state !== "login_required";
    const parts = [];
    if (access.state !== "login_required") {
      if (access.remaining_requests !== null) {
        parts.push(numbers.format(access.remaining_requests) + " AI requests remaining.");
      }
      if (access.remaining_tokens !== null) {
        parts.push("Token allowance remaining: " + numbers.format(access.remaining_tokens) + ".");
      }
      if (access.reset_at) parts.push("Resets " + dateLabel(access.reset_at) + ".");
      if (access.retry_after_seconds) {
        parts.push("Check availability again in " + numbers.format(access.retry_after_seconds) + " seconds.");
      }
    }
    quota.textContent = parts.join(" ");
    quota.hidden = !parts.length;
    updateControls();
  }

  function applyUsage(value) {
    if (!value || typeof value !== "object" || !states.has(value.state)) return false;
    access = normalizedAccess(value);
    renderAccess();
    return true;
  }

  function paragraph(parent, value, className) {
    const element = document.createElement("p");
    element.textContent = value;
    if (className) element.className = className;
    parent.append(element);
    return element;
  }

  function replyLabel(result, mode) {
    if (result.insufficient_evidence) return "Insufficient evidence · no supported answer";
    if (mode === "ai" && text(result.model)) return "AI-generated · " + result.model;
    if (result.retrieval === "previous_answer") return "Summary of the previous answer · no AI call";
    return "From saved records · no AI call";
  }

  function message(role, value) {
    const item = document.createElement("li");
    item.className = "chat-message " + role;
    paragraph(item, role === "reader" ? "You" : "Newark Civic Pulse", "message-author");
    paragraph(item, value, "message-text");
    transcript.append(item);
    return item;
  }

  // Move only the transcript. Leave the page position and keyboard focus alone.
  function showTurnStart(turn) {
    if (!turn || !transcript.clientHeight || transcript.contains(document.activeElement)) return;
    transcript.scrollTop += turn.getBoundingClientRect().top - transcript.getBoundingClientRect().top;
  }

  function clearPending() {
    if (pendingReply) pendingReply.remove();
    pendingReply = null;
  }

  function showPending() {
    clearPending();
    if (!inFlight || root.closest("[data-widget-dialog]")?.hidden) return;
    pendingReply = document.createElement("li");
    pendingReply.className = "chat-message assistant chat-pending";
    pendingReply.setAttribute("data-chat-pending", "");
    // The existing live status announces this once; the dots are decorative.
    pendingReply.setAttribute("aria-hidden", "true");
    paragraph(pendingReply, pendingMode === "ai"
      ? "Generating an answer…" : "Searching saved records…", "message-text");
    const dots = document.createElement("span");
    dots.className = "typing-dots";
    for (let index = 0; index < 3; index += 1) dots.append(document.createElement("span"));
    pendingReply.append(dots);
    transcript.append(pendingReply);
    showTurnStart(pendingReply);
  }

  root.addEventListener("civic:chat-view-changed", () => {
    showPending();
    if (!inFlight) showTurnStart(transcript.lastElementChild);
  });

  function sourceDate(parent, label, value, marker) {
    const line = paragraph(parent, label + ": " + dateLabel(value), "source-line");
    line.setAttribute(marker, "");
  }

  function sourceItem(source, showExcerpt = true) {
    const item = document.createElement("li");
    const metadata = source.metadata && typeof source.metadata === "object" ? source.metadata : {};
    const file = text(metadata.matter_file);
    const title = !showExcerpt && metadata.kind === "agenda_item" && /^[\w-]{1,32}$/.test(file)
      ? "Agenda item " + file : text(source.title, "Public source");
    let official = null;
    try {
      const address = new URL(source.url);
      if (address.protocol !== "https:" || address.username || address.password) throw new Error();
      official = address.href;
    } catch { /* Invalid source addresses stay inert. */ }
    let internal = null;
    try {
      const candidate = typeof window.civicSourcePage === "function" ? window.civicSourcePage(source) : null;
      if (candidate) {
        const address = new URL(candidate, window.location.origin);
        if (address.origin === window.location.origin && address.pathname.startsWith("/sources/")) {
          internal = address.pathname + address.search;
        }
      }
    } catch { /* Fall back to the validated official address. */ }
    if (internal || official) {
      const link = document.createElement("a");
      link.href = internal || official;
      link.textContent = title;
      if (!internal) {
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        link.referrerPolicy = "no-referrer";
      }
      item.append(link);
      if (internal && official) {
        const line = document.createElement("p");
        line.className = "source-official";
        const original = document.createElement("a");
        original.href = official;
        original.textContent = "Official source ↗";
        original.target = "_blank";
        original.rel = "noopener noreferrer";
        original.referrerPolicy = "no-referrer";
        line.append(original);
        item.append(line);
      }
    } else {
      paragraph(item, title + " · Source link unavailable", "source-title");
    }
    const year = metadata.year || metadata.fiscal_year;
    const yearLabel = source.kind === "budget" || metadata.kind === "budget"
      ? "Fiscal year " : "Source year ";
    const period = text(source.period_label)
      || (metadata.meeting_date ? "Meeting date " + metadata.meeting_date : "")
      || (year ? yearLabel + year : "");
    const periodLine = paragraph(item, "Source period: " + (period || "Not provided"), "source-period");
    periodLine.setAttribute("data-source-period", "");
    const documentStatus = text(source.document_status) || text(metadata.status);
    if (documentStatus) paragraph(item, "Document status: " + documentStatus, "source-status");
    if (source.as_of) sourceDate(item, "Data as of", source.as_of, "data-source-as-of");
    if (source.source_updated_at) {
      sourceDate(item, "Source updated", source.source_updated_at, "data-source-updated");
    }
    sourceDate(item, "Fetched", source.fetched_at, "data-source-fetched");
    const freshness = text(source.freshness);
    if (freshness) {
      const freshnessLabels = {
        ok: "Latest cached source check succeeded.",
        stale: "Saved data · this source is stale. Check the dates before using it.",
        error: "Saved data · the latest source check failed.",
        unavailable: "The source is currently unavailable.",
      };
      const state = paragraph(item, freshnessLabels[freshness] || "Freshness: " + freshness, "source-freshness");
      state.setAttribute("data-source-status", freshness);
    }
    if (showExcerpt && text(source.text)) paragraph(item, source.text, "source-excerpt");
    const identifier = text(source.chunk_id) || text(source.id);
    if (identifier) paragraph(item, "Source reference: " + identifier, "source-line");
    return item;
  }

  function evidence(parent, sources, showPrimaryExcerpt, excerpts) {
    const valid = Array.isArray(sources)
      ? sources.filter((source) => source && typeof source === "object" && !Array.isArray(source))
      : [];
    if (!valid.length && !excerpts) return;
    const section = document.createElement("div");
    section.className = "answer-evidence";
    section.setAttribute("data-answer-evidence", "");
    const panel = document.createElement("div");
    panel.id = question.id + "-evidence-" + (++evidenceCount);
    panel.hidden = true;
    const toggle = document.createElement("button");
    toggle.type = "button";
    toggle.className = "evidence-toggle";
    toggle.setAttribute("aria-controls", panel.id);
    toggle.setAttribute("aria-expanded", "false");
    toggle.textContent = "Click to show evidence";
    toggle.addEventListener("click", () => {
      panel.hidden = !panel.hidden;
      toggle.setAttribute("aria-expanded", String(!panel.hidden));
      toggle.textContent = panel.hidden ? "Click to show evidence" : "Click to hide evidence";
      if (panel.hidden) panel.querySelectorAll("details[open]").forEach((details) => { details.open = false; });
    });
    section.append(toggle, panel);
    if (valid.length) {
      const list = document.createElement("ol");
      list.className = "citation-list";
      list.append(sourceItem(valid[0], showPrimaryExcerpt));
      panel.append(list);
    }
    if (valid.length > 1) {
      const details = document.createElement("details");
      const summary = document.createElement("summary");
      const additional = valid.length - 1;
      const label = "Show " + additional + " more source" + (additional === 1 ? "" : "s");
      summary.textContent = label;
      details.addEventListener("toggle", () => {
        summary.textContent = details.open ? "Show fewer sources" : label;
      });
      details.append(summary);
      const remaining = document.createElement("ol");
      remaining.className = "citation-list";
      remaining.start = 2;
      valid.slice(1).forEach((source) => remaining.append(sourceItem(source)));
      details.append(remaining);
      panel.append(details);
    }
    savedExcerpts(panel, excerpts);
    parent.append(section);
  }

  function savedExcerpts(parent, value) {
    if (!value) return;
    const details = document.createElement("details");
    details.className = "answer-details";
    const summary = document.createElement("summary");
    summary.textContent = "Saved excerpts";
    details.append(summary);
    paragraph(details, value, "source-excerpt");
    parent.append(details);
  }

  function renderReply(result, replyMode) {
    const readingLatest = transcript.scrollHeight - transcript.scrollTop - transcript.clientHeight < 80;
    const item = message("assistant", text(result.answer, "No supported answer was returned."));
    const generated = replyMode === "ai" && Boolean(text(result.model));
    paragraph(item, replyLabel(result, replyMode), "message-mode");
    const detailsText = text(result.answer_details);
    evidence(item, result.sources, !generated && !detailsText, detailsText);
    if (result.checked_at) sourceDate(item, "Answer checked", result.checked_at, "data-answer-checked");
    if (readingLatest) showTurnStart(item);
  }

  const historyNode = root.querySelector("[data-conversation-state]");
  const saved = historyNode ? JSON.parse(historyNode.textContent) : null;
  const clearChat = root.querySelector("[data-clear-conversation]");
  let lastReplyID = null;
  let saveTimer;
  let csrfRequest = null;
  let csrfValue = null;
  let saveQueue = Promise.resolve();
  let dirty = false;
  let navigating = false;

  function validTurn(value) {
    return typeof value === "string" && /^[0-9a-f]{32}$/.test(value) ? value : null;
  }

  function csrfToken() {
    if (!csrfRequest) {
      csrfRequest = fetch("/api/csrf", { credentials: "same-origin", cache: "no-store" })
        .then(async (response) => {
          if (!response.ok) throw new Error("Secure session unavailable.");
          csrfValue = (await response.json()).csrf_token;
          return csrfValue;
        }).finally(() => { csrfRequest = null; });
    }
    return csrfRequest;
  }

  function composer() {
    const data = { draft: question.value, mode: mode.value, meeting: meetingContext };
    if (isRetry()) data.retry_token = retryAttempt.request_token;
    return data;
  }

  function options(token, data) {
    const headers = { "Content-Type": "application/json", "X-CSRF-Token": token };
    if (saved?.owner) headers["X-Civic-Chat-Owner"] = saved.owner;
    return { method: "POST", credentials: "same-origin", headers, body: JSON.stringify(data) };
  }

  function flushDraft(force = false) {
    clearTimeout(saveTimer);
    if (!saved || (!dirty && !force)) return saveQueue;
    const data = composer();
    dirty = false;
    saveQueue = saveQueue.catch(() => {}).then(async () => {
      const response = await fetch("/api/civic/conversation/draft", options(await csrfToken(), data));
      if (!response.ok) throw new Error("Draft could not be saved.");
    }).catch((error) => { dirty = true; throw error; });
    return saveQueue;
  }

  function scheduleSave() {
    if (!saved) return;
    dirty = true;
    clearTimeout(saveTimer);
    if (!csrfValue) csrfToken().catch(() => {});
    if (!inFlight) saveTimer = setTimeout(() => flushDraft().catch(() => {
      status.textContent = "Your draft is on this page. Saving is temporarily unavailable.";
    }), 650);
  }

  if (saved) {
    for (const turn of saved.turns) {
      message("reader", turn.question);
      renderReply(turn.result, turn.mode);
      lastReplyID = validTurn(turn.id);
    }
    showTurnStart(transcript.lastElementChild);
    question.value = saved.draft;
    if (saved.mode === "ai" && access.state === "available") mode.value = "ai";
    if (!meetingSeed) meetingContext = checkedMeetingContext(saved.meeting);
    if (saved.retry_token && mode.value === "ai" && question.value.trim()) {
      retryAttempt = { text: question.value.trim(), mode: "ai", reader: null,
        meeting: checkedMeetingContext(saved.meeting), request_token: saved.retry_token };
    }
    // A restored page from the back/forward cache may predate a clear or login.
    window.addEventListener("pageshow", (event) => { if (event.persisted) location.reload(); });
    window.addEventListener("pagehide", () => {
      if (!dirty || !csrfValue || navigating || inFlight) return;
      fetch("/api/civic/conversation/draft", {
        ...options(csrfValue, composer()), keepalive: true,
      }).catch(() => {});
    });
  }

  async function fullView() {
    navigating = true;
    if (inFlight) {
      status.textContent = "Opening Full view after this reply…";
      return;
    }
    try {
      await flushDraft(true);
      location.assign("/ask");
    } catch {
      navigating = false;
      status.textContent = "Could not save the conversation for Full view. Try again.";
    }
  }

  document.querySelector("[data-widget-expand]")?.addEventListener("click", (event) => {
    if (event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    if (!navigating) fullView();
  });

  clearChat?.addEventListener("click", async () => {
    if (inFlight || refreshing || navigating) return;
    refreshing = true;
    form.inert = true;
    clearChat.disabled = true;
    clearTimeout(saveTimer);
    try {
      await saveQueue.catch(() => {});
      const response = await fetch("/api/civic/conversation/clear", options(await csrfToken(), {}));
      if (!response.ok) throw new Error();
      transcript.replaceChildren();
      lastReplyID = null;
      meetingContext = null;
      retryAttempt = null;
      question.value = "";
      mode.value = "search";
      dirty = false;
      status.textContent = "Conversation cleared.";
    } catch { status.textContent = "Could not clear this conversation. Try again."; }
    finally {
      refreshing = false;
      form.inert = false;
      clearChat.disabled = false;
      updateControls();
      question.focus();
    }
  });

  clearMeeting.addEventListener("click", () => {
    if (inFlight || refreshing) return;
    meetingContext = null;
    updateControls();
    scheduleSave();
    status.textContent = "Meeting selection cleared. Ask about another record.";
    question.focus();
  });

  question.addEventListener("input", (event) => {
    draftRevision += 1;
    updateControls();
    if (event.isTrusted) scheduleSave();
  });
  question.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" || event.shiftKey || event.isComposing || event.keyCode === 229) return;
    event.preventDefault();
    if (!event.repeat && !submit.disabled) form.requestSubmit();
  });
  mode.addEventListener("change", () => { draftRevision += 1; updateControls(); scheduleSave(); });
  examples.forEach((button) => {
    button.addEventListener("click", () => {
      if (inFlight) return;
      question.value = button.dataset.question;
      draftRevision += 1;
      updateControls();
      question.focus();
    });
  });
  refresh.addEventListener("click", async () => {
    if (refreshing || inFlight) return;
    refreshing = true;
    updateControls();
    status.textContent = "Checking AI availability…";
    const controller = new AbortController();
    const timeout = window.setTimeout(() => controller.abort(), 20000);
    try {
      const response = await fetch("/api/civic/allowance", {
        credentials: "same-origin", cache: "no-store", signal: controller.signal,
      });
      const result = await response.json();
      if (!response.ok || !applyUsage(result)) throw new Error();
      status.textContent = "AI availability checked. No AI request was made.";
    } catch {
      status.textContent = "Could not check AI availability.";
    } finally {
      window.clearTimeout(timeout);
      refreshing = false;
      updateControls();
    }
  });

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (inFlight || refreshing || !form.reportValidity()) return;
    const value = question.value.trim();
    if (value.length < 3) return;
    if (mode.value === "ai" && access.state !== "available") {
      status.textContent = accessMessage.textContent;
      return;
    }
    const repeat = isRetry();
    let requestToken = null;
    if (mode.value === "ai") {
      try {
        requestToken = repeat ? retryAttempt.request_token : crypto.randomUUID();
      } catch {
        status.textContent = "AI requests need a browser with secure request support.";
        return;
      }
    }
    const attempt = {
      text: value, mode: mode.value, revision: draftRevision,
      request_token: requestToken,
      reader: repeat ? retryAttempt.reader : null,
      meeting: meetingContext,
    };
    clearTimeout(saveTimer);
    inFlight = true;
    if (clearChat) clearChat.disabled = true;
    updateControls();
    status.textContent = attempt.mode === "ai"
      ? "Generating an answer…" : "Searching saved records…";
    if (!attempt.reader) attempt.reader = message("reader", attempt.text);
    pendingMode = attempt.mode;
    showPending();
    let sent = false;
    let confirmed = false;
    const controller = new AbortController();
    const timeout = window.setTimeout(() => controller.abort(), 150000);
    try {
      await saveQueue.catch(() => {});
      const token = await csrfToken();
      const body = { question: attempt.text, mode: attempt.mode };
      if (lastReplyID) body.reply_to = lastReplyID;
      if (attempt.request_token) body.request_token = attempt.request_token;
      if (attempt.meeting) {
        body.context_source_id = attempt.meeting.source_id;
        body.context_source_version = attempt.meeting.version;
      }
      sent = true;
      const response = await fetch("/api/civic/chat", {
        ...options(token, body), signal: controller.signal,
      });
      const result = await response.json();
      if (!result || typeof result !== "object" || Array.isArray(result)) {
        throw new RequestProblem("Could not read the server’s reply. Your question is still in the field.");
      }
      confirmed = true;
      if (attempt.mode === "ai") retryAttempt = null;
      const hasUsage = applyUsage(result.usage);
      if (!response.ok) {
        if (response.status === 429 && attempt.mode === "search") {
          throw new RequestProblem(freeLimitMessage(response.headers));
        }
        if (!hasUsage && attempt.mode === "ai") {
          const state = response.status === 401 ? "login_required"
            : response.status === 429 ? "busy" : response.status === 503 ? "unavailable" : null;
          if (state) applyUsage({ state, retry_after_seconds: response.headers.get("Retry-After") });
        }
        const detail = text(result.detail, "That request could not be completed. Your question is still in the field.");
        throw new RequestProblem(repeat && response.status === 409
          ? detail + " Submit again only if you want to start a new AI request." : detail);
      }
      meetingContext = checkedMeetingContext(result.meeting_context);
      renderMeetingContext();
      clearPending();
      renderReply(result, attempt.mode);
      lastReplyID = validTurn(result.turn_id);
      if (draftRevision === attempt.revision && question.value.trim() === attempt.text && mode.value === attempt.mode) {
        question.value = "";
        draftRevision += 1;
      }
      status.textContent = result.retrieval === "previous_answer"
        ? "Follow-up based on the preceding reply."
        : "Evidence checked against saved sources. Each source keeps its own period and fetch date.";
    } catch (error) {
      clearPending();
      const uncertain = attempt.mode === "ai" && sent && !confirmed;
      if (attempt.mode === "ai" && !confirmed) {
        retryAttempt = attempt;
        dirty = true;
      }
      const detail = uncertain
        ? "Could not confirm whether this AI request completed. You can retry the same request; it will not run twice. A previous answer may not be recoverable."
        : error instanceof RequestProblem
          ? error.message : "The request failed. Your question is still in the field.";
      const item = message("assistant", detail);
      item.classList.add("chat-error");
      status.textContent = uncertain
        ? "Retrying this unchanged question reuses the same request. No automatic retry was made."
        : "Your question and answer mode have been kept.";
    } finally {
      window.clearTimeout(timeout);
      inFlight = false;
      if (clearChat) clearChat.disabled = false;
      pendingMode = null;
      clearPending();
      updateControls();
      if (navigating) fullView();
      else if (dirty && question.value) scheduleSave();
      else dirty = false;
    }
  });

  renderAccess();
})();
