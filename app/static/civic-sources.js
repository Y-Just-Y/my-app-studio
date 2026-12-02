"use strict";

(() => {
  const feeds = new Set(["treasury", "world_debt", "census", "weather", "council"]);
  const identifier = /^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$/;
  const reference = /^[A-Za-z0-9][A-Za-z0-9._-]{0,179}$/;

  function sourcePage(source) {
    if (typeof source === "string") {
      return feeds.has(source) ? "/sources/feeds/" + source : null;
    }
    if (!source || typeof source !== "object" || Array.isArray(source)) return null;
    let id = source.source_id;
    const chunk = typeof source.chunk_id === "string" ? source.chunk_id : "";
    let version = source.version;
    if (!id && reference.test(chunk)) {
      const saved = chunk.match(/^(.+)-v([1-9][0-9]*)-[0-9]{3}$/);
      if (saved) { id = saved[1]; version = Number(saved[2]); }
    }
    const query = new URLSearchParams();
    let feed = null;
    if (id === "live-newark-weather") feed = "weather";
    if (typeof id === "string" && /^live-newark-census-[0-9]{4}$/.test(id)) feed = "census";
    if (feed) {
      if (chunk && !reference.test(chunk)) return null;
      if (chunk) query.set("reference", chunk);
      return "/sources/feeds/" + feed + (query.size ? "?" + query.toString() : "");
    }
    if (typeof id !== "string" || !identifier.test(id)) return null;
    if (version !== undefined && version !== null) {
      if (!Number.isSafeInteger(version) || version < 1 || version > 2147483647) return null;
      query.set("version", String(version));
    }
    if (chunk) {
      if (!reference.test(chunk)) return null;
      query.set("chunk", chunk);
    }
    return "/sources/records/" + encodeURIComponent(id)
      + (query.size ? "?" + query.toString() : "");
  }

  window.civicSourcePage = sourcePage;
})();
