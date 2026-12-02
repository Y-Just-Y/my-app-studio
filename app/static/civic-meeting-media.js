"use strict";

(() => {
  function allowedPlayer(value) {
    try {
      const address = new URL(value);
      if (address.protocol !== "https:" || address.username || address.password || address.port || address.hash) return null;
      if (address.hostname === "www.youtube-nocookie.com"
          && /^\/embed\/[A-Za-z0-9_-]{11}$/.test(address.pathname) && !address.search) return address.href;
      if (address.hostname !== "newark.granicus.com") return null;
      if (/^\/player\/clip\/[1-9][0-9]{0,11}$/.test(address.pathname) && !address.search) return address.href;
      const values = [...address.searchParams.entries()];
      if (address.pathname === "/MediaPlayer.php" && values.length === 4
          && new Set(values.map(([key]) => key)).size === 4
          && values.every(([key, item]) => ["view_id", "clip_id"].includes(key)
            ? /^[1-9][0-9]{0,11}$/.test(item)
            : key === "autostart" ? item === "0" : key === "embed" && item === "1")) return address.href;
    } catch { /* Corrupt saved values must not create a frame. */ }
    return null;
  }

  document.querySelectorAll("[data-meeting-media]").forEach((root) => {
    const load = root.querySelector("[data-load-meeting-player]");
    if (!load) return;
    const unload = root.querySelector("[data-unload-meeting-player]");
    const host = root.querySelector("[data-meeting-player-host]");
    const status = root.querySelector("[data-meeting-player-status]");
    load.hidden = false;
    load.addEventListener("click", () => {
      if (host.querySelector("iframe")) return;
      const address = allowedPlayer(load.dataset.playerUrl);
      if (!address) {
        status.textContent = "This saved player link cannot be opened here. Use the official record or archive.";
        return;
      }
      const frame = document.createElement("iframe");
      frame.src = address;
      frame.title = "Official meeting recording · " + load.dataset.playerProvider;
      frame.referrerPolicy = "no-referrer";
      frame.setAttribute("allow", "fullscreen; picture-in-picture");
      frame.setAttribute("allowfullscreen", "");
      frame.setAttribute("sandbox", "allow-scripts allow-same-origin allow-presentation");
      host.append(frame);
      load.disabled = true;
      unload.hidden = false;
      status.textContent = "Official player requested. Playback availability is controlled by its provider.";
    });
    unload.addEventListener("click", () => {
      host.replaceChildren();
      load.disabled = false;
      unload.hidden = true;
      status.textContent = "Player unloaded. No recording is loaded here.";
      load.focus();
    });
  });
})();
