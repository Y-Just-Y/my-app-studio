"use strict";

(() => {
  let dashboard = document.querySelector("[data-live-dashboard]");
  if (!dashboard) return;

  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
  const timeFormat = new Intl.DateTimeFormat("en-US", {
    timeZone: "America/New_York", hour: "numeric", minute: "2-digit",
    second: "2-digit", hour12: true,
  });
  const dateFormat = new Intl.DateTimeFormat("en-US", {
    timeZone: "America/New_York", weekday: "short", month: "short", day: "numeric",
  });
  let serverBase = 0;
  let monotonicBase = performance.now();
  let clockNodes = {};
  let lastSecond = -1;
  let lastFrame = 0;
  let pollActive = false;
  let pollTimer;

  function calibrate(serverNow) {
    const epoch = Date.parse(serverNow);
    if (!Number.isFinite(epoch)) return;
    serverBase = epoch;
    monotonicBase = performance.now();
    lastSecond = -1;
  }

  function bindClock() {
    clockNodes = {
      hour: dashboard.querySelector("[data-clock-hour]"),
      minute: dashboard.querySelector("[data-clock-minute]"),
      second: dashboard.querySelector("[data-clock-second]"),
      digital: dashboard.querySelector("[data-newark-clock]"),
      date: dashboard.querySelector("[data-newark-date]"),
      landingDigital: document.querySelector("[data-landing-clock]"),
      landingDate: document.querySelector("[data-landing-date]"),
      countdown: dashboard.querySelector("[data-meeting-countdown]"),
    };
    dashboard.querySelectorAll("[data-forecast-date]").forEach((element) => {
      const day = element.getAttribute("datetime");
      if (!/^\d{4}-\d{2}-\d{2}$/.test(day || "")) return;
      const date = new Date(day + "T12:00:00Z");
      if (Number.isFinite(date.getTime())) element.textContent = dateFormat.format(date);
    });
    lastSecond = -1;
  }

  function countdown(now) {
    if (!clockNodes.countdown) return;
    const scheduled = Date.parse(clockNodes.countdown.dataset.meetingCountdown);
    if (!Number.isFinite(scheduled)) {
      clockNodes.countdown.textContent = "Scheduled time unavailable";
      return;
    }
    const seconds = Math.floor((scheduled - now) / 1000);
    if (seconds <= 0) {
      clockNodes.countdown.textContent = "Scheduled time has passed. Check the official record.";
      return;
    }
    const days = Math.floor(seconds / 86400);
    const hours = Math.floor(seconds % 86400 / 3600);
    const minutes = Math.floor(seconds % 3600 / 60);
    const remainder = seconds % 60;
    clockNodes.countdown.textContent = `${days ? days + "d " : ""}${hours}h ${minutes}m ${remainder}s`;
  }

  function renderClock(now) {
    if (!serverBase || (!clockNodes.digital && !clockNodes.landingDigital)) return;
    const second = Math.floor(now / 1000);
    const parts = timeFormat.formatToParts(new Date(now));
    const values = Object.fromEntries(parts.map((part) => [part.type, part.value]));
    const fraction = reducedMotion.matches ? 0 : (now % 1000) / 1000;
    const seconds = Number(values.second) + fraction;
    const minutes = Number(values.minute);
    const hours = Number(values.hour) % 12;
    const hourAngle = hours * 30 + minutes / 2 + (reducedMotion.matches ? 0 : seconds / 120);
    const minuteAngle = minutes * 6 + (reducedMotion.matches ? 0 : seconds / 10);
    if (clockNodes.hour) clockNodes.hour.setAttribute("transform", `rotate(${hourAngle} 100 100)`);
    if (clockNodes.minute) clockNodes.minute.setAttribute("transform", `rotate(${minuteAngle} 100 100)`);
    if (clockNodes.second && !reducedMotion.matches) clockNodes.second.setAttribute("transform", `rotate(${seconds * 6} 100 100)`);
    if (lastSecond !== second) {
      const instant = new Date(now);
      for (const clock of [clockNodes.digital, clockNodes.landingDigital]) {
        if (!clock) continue;
        clock.textContent = timeFormat.format(instant);
        clock.setAttribute("datetime", instant.toISOString());
      }
      for (const date of [clockNodes.date, clockNodes.landingDate]) {
        if (date) date.textContent = dateFormat.format(instant);
      }
      countdown(now);
      lastSecond = second;
    }
  }

  function animate(frame) {
    if (!document.hidden && frame - lastFrame >= (reducedMotion.matches ? 1000 : 33)) {
      renderClock(serverBase + performance.now() - monotonicBase);
      lastFrame = frame;
    }
    window.requestAnimationFrame(animate);
  }

  function refreshMessage(text, failed) {
    const element = dashboard.querySelector("[data-live-refresh-message]");
    if (!element) return;
    if (element.textContent !== text) element.textContent = text;
    element.dataset.refreshFailed = failed ? "true" : "false";
  }

  async function poll() {
    if (document.hidden || pollActive) return;
    pollActive = true;
    const controller = new AbortController();
    const timeout = window.setTimeout(() => controller.abort(), 12000);
    try {
      const response = await fetch("/live-dashboard", {
        credentials: "same-origin", cache: "no-store", signal: controller.signal,
        headers: { "Accept": "text/html" },
      });
      if (!response.ok || !(response.headers.get("content-type") || "").includes("text/html")) throw new Error("Reading update unavailable");
      const html = await response.text();
      if (html.length > 250000) throw new Error("Reading update too large");
      const parsed = new DOMParser().parseFromString(html, "text/html");
      const incoming = parsed.querySelector("[data-live-dashboard]");
      if (!incoming || incoming.querySelector("script, iframe, object, embed")) throw new Error("Reading update could not be checked");
      const currentReadings = document.querySelector("[data-landing-readings]");
      const nextReadings = parsed.querySelector("[data-landing-readings]");
      if (currentReadings && (!nextReadings || nextReadings.querySelector("script, iframe, object, embed"))) throw new Error("Homepage readings could not be checked");
      calibrate(incoming.dataset.serverNow);
      if (currentReadings && !currentReadings.contains(document.activeElement)
          && currentReadings.dataset.readingsRevision !== nextReadings.dataset.readingsRevision) {
        currentReadings.replaceWith(nextReadings);
        bindClock();
      }
      const calendarCheck = document.querySelector("[data-legistar-observation]");
      const updatedCheck = parsed.querySelector("[data-legistar-observation]");
      if (calendarCheck && updatedCheck && !updatedCheck.querySelector("script, iframe, object, embed")
          && calendarCheck.dataset.legistarObservation !== updatedCheck.dataset.legistarObservation) {
        calendarCheck.replaceWith(updatedCheck);
      }
      const focusInside = document.activeElement && dashboard.contains(document.activeElement);
      const ownerChanged = incoming.dataset.layoutOwner !== dashboard.dataset.layoutOwner;
      const editing = dashboard.dataset.layoutEditing === "true";
      if (incoming.dataset.revision !== dashboard.dataset.revision
          && (ownerChanged || (!focusInside && !editing))) {
        dashboard.replaceWith(incoming);
        dashboard = incoming;
        bindClock();
        document.dispatchEvent(new CustomEvent("civic:dashboard-updated"));
      }
      renderClock(serverBase + performance.now() - monotonicBase);
      refreshMessage("The page checks for refreshed readings every minute while open. Source publication schedules vary.", false);
    } catch (_error) {
      refreshMessage("The page update could not be checked. Saved readings and their source dates remain visible.", true);
    } finally {
      window.clearTimeout(timeout);
      pollActive = false;
    }
  }

  function schedulePoll() {
    window.clearTimeout(pollTimer);
    pollTimer = window.setTimeout(async () => {
      await poll();
      schedulePoll();
    }, 60000);
  }

  calibrate(dashboard.dataset.serverNow);
  bindClock();
  renderClock(serverBase);
  window.requestAnimationFrame(animate);
  schedulePoll();
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) {
      poll().finally(schedulePoll);
    }
  });
})();
